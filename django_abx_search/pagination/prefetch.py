"""Bounded, cancellable reads of ordered Django querysets."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
from queue import Empty, Full, Queue
from typing import Any

from django.core.exceptions import FieldDoesNotExist
from django.db import DatabaseError, connections
from django.db.models import BooleanField, Func, Q, QuerySet
from django.db.models.lookups import In
from django.db.models.sql import Query
from django.db.models.sql.where import WhereNode

from .paginators import sql_predicate_cost

PAGE_SIZE = 64
# Share one ceiling across requests instead of creating a connection pool per query.
MAX_SQL_READERS = 8
SQL_READERS = ThreadPoolExecutor(max_workers=MAX_SQL_READERS, thread_name_prefix="search-sql")


class CandidateRowPredicate(Func):
    # Use an equivalent point lookup when the paginator has already chosen row IDs.

    arity = 2

    def __init__(self, indexed, point, *, candidates=None, group=None):
        super().__init__(indexed, point, output_field=BooleanField())
        self.candidates = candidates
        self.group = group

    def get_cost_expressions(self):
        # The two forms are alternatives, not cumulative work. Global scan
        # planning costs the indexed form; bounded verification uses the other.
        return self.source_expressions[:1]

    def as_sql(self, compiler, connection, function=None, template=None, arg_joiner=None, **extra_context):
        indexed, point = self.source_expressions
        return compiler.compile(point if getattr(compiler.query, "_candidate_row", False) else indexed)


@contextmanager
def prefetch_sql(rows, stop_event, ready, *, scope=None, concurrency=None, reader_limit=None):
    """Read SQL on its owning thread with bounded buffering and cancellation."""
    stopped = threading.Event()
    pages = Queue(maxsize=2 * PAGE_SIZE)
    drivers = {}
    cursor = None
    workers = 1
    if reader_limit and scope is not None and sql_predicate_cost(rows.query)[0]:
        workers = max(1, min(MAX_SQL_READERS, reader_limit()))
    minimum_window = PAGE_SIZE * (4 if workers > 1 else 1)
    window = minimum_window
    parallelism = 1
    finished = threading.Event()
    pending = set()
    errors = []
    state_lock = threading.RLock()
    input_lock = threading.Lock()
    context = copy_context()
    prepared = False
    exhausted = False
    input_counts = {}

    def materialize(expression) -> Any:
        # IN subqueries normally run once per SQL statement. Windowing must not
        # repeat a shared relation scan for every window. Keep only genuinely
        # small, independent results; large sets and correlated queries retain
        # their database plan instead of growing Python memory or bind lists.
        if isinstance(expression, CandidateRowPredicate):
            indexed, point = expression.get_source_expressions()
            indexed = materialize(indexed)
            # Windows already bound candidates. Reuse a small shared
            # posting set, or use the operator's equivalent indexed point probe;
            # never rebuild a large global posting set for every input window.
            return materialize(point) if sql_predicate_cost(indexed)[1] else indexed
        if isinstance(expression, In) and isinstance(expression.rhs, Query) and not expression.rhs.get_external_cols():
            query = expression.rhs
            fields = (*query.values_select, *query.annotation_select)
            if len(fields) == 1 and query.model is not None:
                if sql_predicate_cost(query)[0]:
                    # LIMIT on matching output does not bound a sparse scan.
                    # Only prepare expensive shared sets from a bounded input
                    # relation; larger ones use their equivalent point probe.
                    # Counting a bounded primary-key projection reads no JSON.
                    if query.model not in input_counts:
                        inputs = query.model._base_manager.using(rows.db).order_by().values("pk")[: PAGE_SIZE * PAGE_SIZE + 1]
                        input_counts[query.model] = inputs.count()
                    if input_counts[query.model] > PAGE_SIZE * PAGE_SIZE:
                        return expression
                probe = QuerySet(model=query.model, query=query.clone(), using=rows.db).values_list(*fields, flat=True)
                values = list(probe[: PAGE_SIZE + 1])
                if len(values) <= PAGE_SIZE:
                    result = expression.copy()
                    result.rhs = values
                    return result
        if isinstance(expression, WhereNode):
            result = expression.clone()
            result.children = [materialize(child) for child in expression.children]
            return result
        if not isinstance(expression, Query) and hasattr(expression, "get_source_expressions"):
            result = expression.copy()
            result.set_source_expressions([materialize(child) for child in expression.get_source_expressions()])
            return result
        return expression

    def cancelled():
        return stopped.is_set() or (stop_event is not None and stop_event.is_set())

    def produce():
        nonlocal cursor, window, rows, scope, prepared, exhausted, parallelism
        connection = connections[rows.db]
        read_only = None
        driver = None
        buffered = False
        try:
            if cancelled():
                return
            connection.ensure_connection()
            driver = connection.connection
            with state_lock:
                drivers[id(driver)] = (driver, connection.Database.Error)
            if connection.vendor == "sqlite":
                # This connection is private to a read-only search producer.
                # Cancellation also interrupts a sparse scan between matches.
                read_only = connection.connection.execute("PRAGMA query_only").fetchone()[0]
                connection.connection.execute("PRAGMA query_only=ON")
                connection.connection.set_progress_handler(lambda: int(cancelled()), 5000)
            # A sparse scan can take seconds to fill a batch. Buffer rows as
            # they arrive; the consumer assembles only what is already ready.
            current = rows
            timing = None
            if scope is not None:
                # Reserve disjoint input ranges before doing expensive work.
                # Completing a later range first must neither skip an earlier
                # range nor turn its unfinished membership into a negative.
                with input_lock:
                    if exhausted or cancelled():
                        return True
                    if not prepared:
                        rows = rows.all()
                        rows.query.where = materialize(rows.query.where)
                        scope = scope.all()
                        scope.query.where = materialize(scope.query.where)
                        if sql_predicate_cost(scope.query)[0]:
                            # Input discovery is only a necessary restriction.
                            # Keep small prepared sets, but never repeat an
                            # unbounded JSON scan to locate every input range.
                            # The exact rows query retains permissions/filters.
                            scope = rows.model._base_manager.using(rows.db).all()
                        prepared = True
                    current = rows
                    candidates = scope.order_by("pk")
                    if cursor is not None:
                        candidates = candidates.filter(pk__gt=cursor)
                        current = current.filter(pk__gt=cursor)
                    size = window
                    ids = list(candidates.values_list("pk", flat=True)[:size])
                    exhausted = len(ids) < size
                    if not ids:
                        return True
                    cursor = ids[-1]
                    current = current.filter(pk__lte=cursor)
                # Relation preparation and waiting for an input range are not
                # per-row work, so exclude them from adaptive slice timing.
                timing = time.monotonic(), time.thread_time(), size
            iterator = current.iterator(chunk_size=1)
            try:
                for row in iterator:
                    while not cancelled():
                        try:
                            pages.put(row, timeout=0.1)
                            ready.set()
                            break
                        except Full:
                            buffered = True
                    if cancelled():
                        return
            finally:
                iterator.close()
            if timing is not None:
                started, cpu_started, size = timing
                # Adapt by measured work, not field names. Cheap predicates
                # cover larger windows; costly JSON keeps short slices. Bound
                # growth and setup overhead while aiming for 100ms slices.
                elapsed = max(time.monotonic() - started, 0.001)
                with input_lock:
                    window = max(minimum_window, min(PAGE_SIZE * PAGE_SIZE, size * 4, int(size * 0.1 / elapsed)))
                # Start every operand with one reader. Extra readers help a
                # disk-bound scan, but make Python-backed SQL predicates fight
                # over the GIL and delay selective operands. Grow only after
                # observing substantial waits in actual work for this source.
                if elapsed >= 0.05 and time.thread_time() - cpu_started < elapsed / 2 and not buffered:
                    with state_lock:
                        parallelism = min(workers, parallelism + 1)
                return False
            return True
        except DatabaseError:
            # Disconnecting intentionally interrupts SQL. Preserve real query
            # errors while active without reporting cancellation as a failure.
            if not cancelled():
                raise
        finally:
            with state_lock:
                drivers.pop(id(driver), None)
            if read_only is not None and connection.connection is not None:
                # A connection pool may share physical SQLite connections across threads.
                # Return the original state so a later request neither inherits
                # this cancellation callback nor becomes accidentally read-only.
                connection.connection.set_progress_handler(None, 0)
                connection.connection.execute(f"PRAGMA query_only={read_only}")
            connection.close()

    def completed(done):
        with state_lock:
            pending.remove(done)
            if not done.cancelled():
                if error := done.exception():
                    errors.append(error)
                    stopped.set()
                elif not cancelled() and done.result() is False:
                    # Return each continuation to the shared queue so other
                    # searches/operators can run between bounded input slices.
                    limit = min(parallelism, concurrency() if concurrency else workers)
                    while len(pending) < limit:
                        future = SQL_READERS.submit(context.copy().run, produce)
                        pending.add(future)
                        future.add_done_callback(completed)
            if not pending:
                finished.set()
        ready.set()

    with state_lock:
        pending.add(SQL_READERS.submit(context.copy().run, produce))
        for future in tuple(pending):
            future.add_done_callback(completed)

    def read():
        with state_lock:
            if errors:
                raise errors[0]
            if cancelled():
                return None
        batch = []
        while len(batch) < PAGE_SIZE:
            try:
                batch.append(pages.get_nowait())
            except Empty:
                break
        if batch:
            return batch
        if finished.is_set():
            # Completion can race the empty read above. Check once more after
            # joining the producer so its last row is never mistaken for EOF.
            if errors:
                raise errors[0]
            try:
                return [pages.get_nowait()]
            except Empty:
                return None
        return ()

    try:
        yield read
    finally:
        stopped.set()
        with state_lock:
            futures, active = tuple(pending), tuple(drivers.values())
        for future in futures:
            future.cancel()
        # psycopg supports cancelling a running query from another thread.
        # SQLite uses the progress handler above on its owning connection.
        for driver, error_type in active:
            if cancel := getattr(driver, "cancel", None):
                try:
                    cancel()
                except error_type:
                    # The producer can finish/close between this check and
                    # cancel(); a disconnected consumer has no more work.
                    pass


def indexed_predicate(model, predicate):
    # Recognize direct B-tree probes in a compiled Django Q, regardless of operator name.
    for part in predicate.children:
        if isinstance(part, CandidateRowPredicate):
            part = part.source_expressions[0]
        if isinstance(part, Q):
            if not indexed_predicate(model, part):
                return False
        elif isinstance(part, tuple) and isinstance(part[0], str):
            field_name, _, lookup = part[0].partition("__")
            if lookup not in ("", "exact", "in", "gt", "gte", "lt", "lte", "range"):
                return False
            try:
                field = model._meta.pk if field_name == "pk" else model._meta.get_field(field_name)
            except FieldDoesNotExist:
                return False
            # Generated columns and compound indexes are declared on Meta.
            # An unconditional leading column supports the same B-tree seek.
            if not (
                field.primary_key
                or field.unique
                or field.db_index
                or any(i.fields and not i.condition and i.fields[0].lstrip("-") == field.name for i in model._meta.indexes)
            ):
                return False
        else:
            return False
    return bool(predicate.children)


def iter_ranked_ids(waves, ordering, *, limit=None, stop_event=None, parallel=False, progress=None):
    """Use this when some matches should appear before others, such as exact titles before partial titles.

    Pass `waves` as a list of queryset and filter pairs in priority order. The iterator yields primary
    keys once, sorting each group by `ordering` and stopping at `limit` if supplied.
    """
    # ORDER BY CASE must evaluate every rank before returning even one ID.
    # Each wave can overlap every preceding row, so each needs at most the
    # same page and lookahead. No collection-sized ID list crosses into Python.
    waves = tuple(waves)
    if progress:
        progress.passes = (0, len(waves))

    def rows(wave):
        scope, predicate = wave
        return scope.filter(predicate).order_by(*ordering).values_list("pk", flat=True)[:limit]

    def matches():

        # A new connection has a cold SQLite page cache. Overlap independent
        # scalar and JSON scans only after the indexed seeks fall short. A
        # separate reader cannot see the caller's uncommitted rows.
        scope, _ = waves[-1]
        overlap = parallel and limit and len(waves) >= 2 and not connections[scope.db].in_atomic_block
        # Prefetch can finish out of order. Count only exhausted passes,
        # including empty ones, even when a page fills partway through.
        for completed, wave in enumerate(waves[:-2] if overlap else waves, 1):
            yield from rows(wave).iterator(chunk_size=1)
            if progress:
                progress.passes = (completed, len(waves))
        if not overlap:
            return
        ready = threading.Event()
        with prefetch_sql(rows(waves[-1]), stop_event, ready) as read:
            yield from rows(waves[-2]).iterator(chunk_size=1)
            if progress:
                progress.passes = (len(waves) - 1, len(waves))
            while True:
                ready.clear()
                batch = read()
                if batch is None:
                    if progress:
                        progress.passes = (len(waves), len(waves))
                    return
                if batch:
                    yield from batch
                else:
                    ready.wait()

    seen = set()
    for pk in matches():
        if pk not in seen:
            seen.add(pk)
            yield pk
            if len(seen) == limit:
                return
