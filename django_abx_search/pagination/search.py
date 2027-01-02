"""Stream and verify primary keys within a caller-provided queryset."""

import math
import threading
import time
from collections import defaultdict
from contextlib import ExitStack, nullcontext
from functools import cached_property

from django.db import connections
from django.db.models import Case, Exists, OuterRef, Q, QuerySet, Value, When

from .paginators import sql_predicate_cost
from .prefetch import MAX_SQL_READERS, PAGE_SIZE, CandidateRowPredicate, prefetch_sql


class QuerySetSearch:
    """Create one search per request with the queryset the user may see.

    Call `stream_sql(condition)` with a Django `Q` filter to read matching primary keys as the database
    finds them. The iterator tracks which IDs it has yielded to avoid duplicates. Set the supplied
    `stop_event` to cancel the search.
    """

    def __init__(self, scope, *, stop_event=None, streaming=False, progress=None, reader_limit=None):
        self.scope = scope
        self.stop_event = stop_event
        self.streaming = streaming
        self.progress = progress
        self.reader_limit = reader_limit
        self.partial = False
        self.deadline = math.inf
        self.indexed_candidates = False

    def phase(self, name, provider="", **timing):
        return self.progress.phase(name, provider, **timing) if self.progress else nullcontext()

    def sql_rows(self, rows, *, activity="sql"):
        # On SQLite most of a sparse scan runs in fetchmany(), after execute()
        # returns. Attribute the wait for each next row, including the last one.
        return self.progress.reading(rows, activity) if self.progress else rows

    def active(self):
        if self.stop_event and self.stop_event.is_set():
            return False
        if not self.streaming and time.monotonic() >= self.deadline:
            self.partial = True
            return False
        return True

    @cached_property
    def index_probe_scope(self):
        # On SQLite a low-selectivity permissions equality can displace
        # more selective indexes. Seek in the indexed field first,
        # checking the original scope by PK for each candidate (including
        # both ends of a relationship). PostgreSQL can plan the join itself.
        if self.scope.query.where and connections[self.scope.db].vendor == "sqlite":
            permitted = self.scope.filter(pk=OuterRef("pk"))
            return self.scope.model._base_manager.using(self.scope.db).filter(Exists(permitted))
        return self.scope

    def witnesses(self, predicate, *, indexed=False):
        # No sort is requested in this lane. Let the DB walk its chosen index
        # and return the first row without building a temporary sort table.
        scope = self.index_probe_scope if indexed else self.scope
        rows = scope.filter(predicate).order_by().values_list("pk", flat=True)
        # A bounded index seek can verify the remaining conditions directly
        # on candidate IDs without building complete posting sets.
        if indexed and self.indexed_candidates:
            rows.query._candidate_row = True
        return rows

    def indexed_waves(self, predicate):
        # SQLite can turn A OR B into a full table scan even when both
        # alternatives have an index. Each outer disjunct is a sufficient
        # proof; keep AND and negated groups together. Seek direct keys before
        # materializing a subquery.
        waves = [predicate]
        if predicate.connector == Q.OR and not predicate.negated:
            waves = [Q(child) for child in predicate.children]
            waves.sort(key=lambda wave: any(isinstance(value, QuerySet) for value in wave.flatten()))
        return waves

    def indexed_witnesses(self, predicate):
        waves = self.indexed_waves(predicate)
        seen = set()
        # A second page can be requested while the remaining SQL is running.
        # Keep the exclusion list bounded for the exhaustive pass below.
        limit = 2 * PAGE_SIZE
        for wave in waves:
            if not self.active():
                return
            for pk in self.witnesses(wave, indexed=True)[:limit].iterator(chunk_size=1):
                if not self.active():
                    return
                if pk not in seen:
                    seen.add(pk)
                    yield pk
                    if len(seen) == limit:
                        return

    def stream_sql(self, predicate, *, scope=None):
        # Yield distinct primary keys that match a Django `Q` condition as the database finds them. An
        # explicit `scope` replaces the original queryset.
        scope = self.scope if scope is None else scope
        # Independent key sets lose Django's same-row requirement when two
        # conditions share a multi-valued join. Use the original query there,
        # and for transactions whose writes are invisible to other readers.
        query = scope.filter(predicate)
        joins_many = any(
            field.one_to_many or field.many_to_many
            for join in query.query.alias_map.values()
            if (field := getattr(join, "join_field", None)) is not None
        )
        if joins_many or connections[scope.db].in_atomic_block:
            rows = query.order_by().values_list("pk", flat=True).distinct()
            for pk in self.sql_rows(rows.iterator(chunk_size=1)):
                if not self.active():
                    return
                yield pk
            return
        ready = threading.Event()
        started = time.monotonic()
        predicates = {}

        def collect(node):
            # A negation is meaningful only once its whole operand is known.
            # A single Q child keeps a group together in one reader when
            # its terms share a scan.
            if not node.negated and node.connector in {Q.AND, Q.OR} and len(node.children) > 1:
                parts = (collect(child if isinstance(child, Q) else Q(child)) for child in node.children)
                return Q(*parts, _connector=node.connector)
            predicates[node] = None
            return node

        tree = collect(predicate)
        costs = {node: sql_predicate_cost(node) for node in predicates}
        seen = {node: set() for node in predicates}
        complete = set()
        if self.progress:
            self.progress.passes = (0, len(predicates))

        def bounds(node, candidates=None):
            if node in predicates:
                if candidates is None:
                    # None means the unfinished source can still match any ID.
                    return seen[node] if node in complete else None
                return candidates & seen[node]
            parts = [bounds(child, candidates) for child in node.children]
            if node.connector == Q.OR:
                return None if any(part is None for part in parts) else set.union(*parts)
            known = [part for part in parts if part is not None]
            return set.intersection(*known) if known else None

        def residual(node, pk):
            if node in predicates:
                if pk in seen[node]:
                    return True
                return False if node in complete else node
            decisive = node.connector == Q.OR
            parts = [residual(child, pk) for child in node.children]
            if any(part is decisive for part in parts):
                return decisive
            unknown = [part for part in parts if not isinstance(part, bool)]
            return Q(*unknown, _connector=Q.OR if decisive else Q.AND) if unknown else not decisive

        readers = {}

        def concurrency():
            # Independent operands already overlap their work. Let a selective
            # one finish and narrow the Boolean expression before giving broad
            # scans extra readers; the last operand can then use the free slots.
            return 1 if len(readers) > 1 else MAX_SQL_READERS

        with ExitStack() as readers_stack:
            for node in sorted(predicates, key=costs.__getitem__):
                rows = scope.filter(node).order_by().values_list("pk", flat=True)
                # Costly predicates share input windows across readers, including
                # when they are the only operand left. Cheap scans keep one cursor
                # unless slicing is necessary to let queued operands make progress.
                window_scope = scope if costs[node][0] or len(predicates) > MAX_SQL_READERS else None
                readers[node] = readers_stack.enter_context(
                    prefetch_sql(rows, self.stop_event, ready, scope=window_scope, reader_limit=self.reader_limit, concurrency=concurrency),
                )
            emitted = set()
            while readers and self.active():
                ready.clear()
                progressed = False
                for node, reader in tuple(readers.items()):
                    page = reader()
                    if page is None:
                        del readers[node]
                        complete.add(node)
                        if self.progress:
                            self.progress.passes = (len(complete), len(predicates))
                        candidates = bounds(tree)
                        if candidates is not None and len(candidates) <= PAGE_SIZE:
                            # Completed selective operands bound the whole Boolean
                            # expression, including unions of sparse AND branches.
                            # Cancel broad scans and group the remaining point checks
                            # by unresolved proof; completed work is never repeated.
                            readers_stack.close()
                            groups = defaultdict(list)
                            for pk in candidates - emitted:
                                predicate = residual(tree, pk)
                                if predicate is not False:
                                    groups[Q() if predicate is True else predicate].append(pk)
                            for predicate, ids in groups.items():
                                rows = scope.filter(pk__in=ids).filter(predicate)
                                rows.query._candidate_row = True
                                activity = "json" if sql_predicate_cost(predicate)[0] else "sql"
                                yield from self.sql_rows(
                                    rows.order_by().values_list("pk", flat=True).iterator(chunk_size=1), activity=activity
                                )
                            return
                        progressed = True
                        continue
                    progressed |= bool(page)
                    seen[node].update(page)
                    bounded = bounds(tree, set(page))
                    assert bounded is not None
                    matches = bounded - emitted
                    emitted.update(matches)
                    yield from matches
                if not progressed:
                    activity = "json" if any(costs[node][0] for node in readers) else "sql"
                    with self.phase(activity, started=started):
                        ready.wait(0.1)

    def ranked_rows(self, scope, certain, tiers):
        remaining = scope.order_by()
        rank = Case(*(When(tier, then=Value(i)) for i, tier in enumerate(tiers)), default=Value(len(tiers)))
        later = [[] for _ in tiers]
        # SQL evaluates the rank only for matches. Keep their IDs by tier so
        # top matches stream immediately without a catalog-wide ORDER BY.
        rows = remaining.filter(certain).values_list("pk", rank)
        for pk, priority in self.sql_rows(rows.iterator(chunk_size=1)):
            if not self.active():
                return
            if priority:
                later[priority - 1].append(pk)
            else:
                yield pk
        for group in later:
            for pk in group:
                if not self.active():
                    return
                yield pk

    def candidate_rows(self, ids, certain, possible):
        # Check proposed IDs against the original queryset. Each result pairs a primary key with a boolean
        # indicating a confirmed match.
        if possible is False:
            return ()
        # Use the permission scope, not the full possible predicate: the
        # latter can reintroduce expensive conditions deferred by the cost
        # bounds. Keep unresolved scoped rows available for subsequent checks.
        rows = self.scope.filter(pk__in=ids).order_by()
        # A provider page already supplies point keys. Checking its own
        # related records avoids rebuilding whole-index posting sets per page.
        rows.query._candidate_row = True
        if isinstance(possible, Q):
            rows = rows.filter(possible)
        # The scope and any remaining SQL-only condition are checked in
        # one query. Unknowns can use this posting with a later index or
        # file result, but must not appear in the stream until confirmed.
        if certain == possible:
            proven = Value(True)
        elif isinstance(certain, Q):
            proven = Case(When(certain, then=Value(True)), default=Value(False))
        else:
            proven = Value(certain)
        return self.sql_rows(rows.values_list("pk", proven))

    def candidate_pages(self, qs):
        # Yield each page of records with its starting offset. Explicit ordering takes priority, otherwise
        # records follow primary key order.
        ordered = bool(qs.query.order_by)
        if ordered:
            if not getattr(qs, "totally_ordered", False):
                qs = qs.order_by(*qs.query.order_by, "pk")
        else:
            qs = qs.order_by("pk")
        offset, cursor = 0, None
        while self.active():
            # Close the DB cursor before doing external work. Keyset pagination is cheap when rank has no explicit sort.
            if ordered:
                page = list(self.sql_rows(qs[offset : offset + PAGE_SIZE]))
            else:
                page = list(self.sql_rows((qs.filter(pk__gt=cursor) if cursor is not None else qs)[:PAGE_SIZE]))
            if not page:
                break
            yield offset, page
            if len(page) < PAGE_SIZE:
                break
            cursor = page[-1].pk
            offset += PAGE_SIZE

    def candidate_scope(self, necessary):
        if isinstance(necessary, Q) and sql_predicate_cost(necessary)[0]:
            # Reuse a small shared set when available, otherwise verify each
            # candidate with a point lookup instead of rescanning every window.
            witnesses = self.witnesses(necessary)
            return self.scope.filter(
                CandidateRowPredicate(
                    Q(pk__in=witnesses),
                    Q(Exists(witnesses.filter(pk=OuterRef("pk")))),
                ),
            )
        return self.scope

    def prefetch_matches(self, stack, ready, certain, *, possible, cheap, candidate_scope):
        # Read cheap hits and remaining exact matches concurrently within the original scope.
        readers = []
        remaining = self.scope.order_by()
        if isinstance(possible, Q):
            remaining = remaining.filter(possible)
            candidate_scope = candidate_scope.filter(possible)

        def start(rows, window_scope=None):
            activity = "json" if sql_predicate_cost(rows.query)[0] else "sql"
            reader = prefetch_sql(rows, self.stop_event, ready, scope=window_scope, reader_limit=self.reader_limit)
            readers.append((stack.enter_context(reader), activity))

        # A cheap sufficient condition can publish directly. Requiring the
        # expensive upper bound again would delay every ready match.
        if isinstance(cheap, Q):
            start(self.witnesses(cheap))
            remaining = remaining.exclude(cheap)
        # Only necessary restrictions locate the input windows. Repeating the
        # cheap checks there duplicates work across sparse result sets.
        start(remaining.filter(certain).values_list("pk", flat=True), candidate_scope)
        if self.progress:
            self.progress.passes = (0, len(readers))
        return readers

    def sql_pages(self, readers, *, ready=None, started=None):
        # Poll each reader once or, with a wakeup event, drain the remaining pages.
        while readers and self.active():
            if ready is not None:
                ready.clear()
            progressed = False
            for reader, activity in tuple(readers):
                page = reader()
                if page is None:
                    readers.remove((reader, activity))
                    # The same readers are polled between index pages. Once
                    # drained, the next wait belongs solely to the provider.
                    if self.progress and self.progress.passes:
                        maximum = self.progress.passes[1]
                        self.progress.passes = (maximum - len(readers), maximum) if readers else None
                    # Completing a reader is progress, even when it had no rows.
                    progressed = True
                    yield ()
                elif page:
                    progressed = True
                    yield page
            if ready is None:
                return
            if readers and not progressed:
                with self.phase(readers[0][1], started=started):
                    ready.wait(0.1)
