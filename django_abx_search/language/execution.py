"""Search a scoped Django queryset using SQL and external providers together."""

import logging
import math
import threading
import time
from abc import ABC, abstractmethod
from collections import defaultdict
from contextlib import ExitStack, closing
from functools import cached_property
from itertools import chain, islice
from subprocess import SubprocessError
from typing import TYPE_CHECKING, Any

from django.core.exceptions import EmptyResultSet
from django.db import connections
from django.db.models import Case, Q, Value, When

from django_abx_search.backends import filter_search_ids, iter_backend_content_ids, prefetch_pages
from django_abx_search.pagination.paginators import sql_predicate_cost
from django_abx_search.pagination.prefetch import PAGE_SIZE

from . import has_uppercase, leaves, positive_terms, simplify
from .search import SQLSearch

logger = logging.getLogger(__name__)


def _pages(items):
    # itertools.batched requires Python 3.12. Leave unconsumed results in
    # the provider iterator when a client stops after the first page.
    source = iter(items)
    while page := tuple(islice(source, PAGE_SIZE)):
        yield page


class ProviderSearch(SQLSearch, ABC):
    """Combine database filters and full-text results within the original queryset.

    Set backend to the selected provider. Add sufficient SQL matches for external
    terms to evidence, and implement provider() to check unresolved candidates.
    stream() yields primary keys. queryset() retains explicit ordering and exposes
    search_partial when a provider or a time budget limited the result.
    """

    timeout = 8.0
    candidate_related = ()
    candidate_fields = ()
    scan_exempt_fields = ()
    # Only searches with a fallback provider observe its first connection
    # and enforce a scan budget. The application owns availability policy.
    if TYPE_CHECKING:

        def observe_backend(self, connected: bool) -> None: ...
        def scan_available(self) -> bool: ...

    scan_deadline: float | None = None
    fallback_candidates = 0
    search_fallback = None
    backend_handshake: bool | None = None
    backend_started: float | None = None
    page_cache: dict
    extra_hits = None
    remaining_hits = None

    @abstractmethod
    @cached_property
    def backend(self) -> Any:
        """The selected search backend, or None when no index or scanner is enabled."""

    @abstractmethod
    def provider(self, backend, terms, rows):
        """Yield (key, answers, scores) for candidates, with answers and scores keyed by term.
        An omitted answer is unknown and cannot satisfy a negation.
        """

    @cached_property
    def env(self):
        return {}

    def normalize(self, value):
        return self.scope.model._meta.pk.to_python(value)

    @cached_property
    def index(self):
        return self.backend

    def content_ids(self, word, timeout):
        return iter_backend_content_ids(self.index, word.value, environ=self.env, timeout=timeout, stop_event=self.stop_event)

    def ranked_metadata(self, terms, certain, scope):
        return self.sql_rows(scope.filter(certain).order_by().values_list("pk", flat=True).iterator(chunk_size=1))

    def queryset(self):
        queryset = self.sql_queryset()
        if queryset is not None:
            return queryset
        # Forms, exports and REST pagination require a queryset; the SSE path
        # consumes stream() directly and publishes before expensive reads finish.
        ids = list(self.stream())
        qs = filter_search_ids(self.scope, ids)
        if not self.scope.query.order_by and ids:
            # Keep SQL size bounded even for broad metadata branches.
            head = ids[:500]
            qs = qs.order_by(Case(*(When(pk=pk, then=Value(i)) for i, pk in enumerate(head)), default=Value(len(head))), "pk")
        qs.search_partial = self.partial
        return qs

    def sqlite_scope_records(self, lookup, scope, term, environment, *, slots, backend, limit):
        from django.db.backends.sqlite3.base import SQLiteCursorWrapper

        # Compile the authorized queryset here. Providers receive a bound
        # subquery, never SQL supplied by the browser or a collection of IDs.
        try:
            sql, params = scope.query.get_compiler(using=scope.db).as_sql()
        except EmptyResultSet:
            return
        if not self.active():
            return
        with self.phase("queue"):
            while not slots.acquire(timeout=0.1):
                if not self.active() or time.monotonic() >= self.deadline:
                    return
        try:
            # Use the backend's functions and collations for nested operators.
            # Close this physical connection instead of returning an attached
            # database or a query-specific score function to the shared pool.
            reader = connections[scope.db].copy()
            with closing(reader.get_new_connection(reader.get_connection_params())) as db:
                db.execute("PRAGMA query_only=ON")
                db.set_progress_handler(lambda: int(not self.active() or time.monotonic() >= self.deadline), 5000)
                with closing(db.cursor(factory=SQLiteCursorWrapper)) as cursor:
                    sql = cursor.convert_query(sql)
                with self.phase("provider", backend.name):
                    yield from lookup(
                        term.value,
                        connection=db,
                        sql=sql,
                        params=params,
                        environ=environment,
                        timeout=max(0, self.deadline - time.monotonic()),
                        limit=limit,
                    )
        finally:
            slots.release()

    def ranked_hits(self, scope, records, *, candidates=None, limit):
        results = {}
        try:
            for record in records:
                if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                    continue
                pk = self.normalize(record["id"])
                if pk is None:
                    continue
                score = record.get("score")
                if (candidates is None or pk in candidates) and (type(score) is int or (type(score) is float and math.isfinite(score))):
                    results[pk] = max(results.get(pk, -math.inf), score)
                    if len(results) == limit:
                        break
        finally:
            records.close()
        # A ranked provider can omit valid records with missing embeddings
        # and may return only its best hits. This is not exhaustive membership.
        self.partial = True
        # Recheck the live collection after provider work: the original
        # permissions and metadata filters can change before results return.
        current_hits = scope.filter(pk__in=results).values_list("pk", flat=True).distinct()
        if self.scope.query.order_by:
            yield from current_hits
        else:
            yield from sorted(current_hits.order_by(), key=lambda pk: (-results[self.key(pk)], pk))

    def stream(self):
        # Closing a partially consumed stream also releases its prefetched index pages.
        with ExitStack() as stack:
            yield from self._stream(stack)

    def _stream(self, stack):
        qs = self.scope
        with self.phase("planning"):
            matches = self.sql_queryset()
        if matches is not None:
            yield from self.stream_queryset(matches)
            return
        self.deadline = time.monotonic() + self.timeout
        with self.phase("planning"):
            certain, possible = self._bounds(self.tree, self.sql, self.evidence)
        if possible is False:
            return
        if isinstance(possible, Q):
            qs = qs.filter(possible)
        ordered = bool(qs.query.order_by)
        predicates = self.sql | self.evidence
        flags = {f"_search_filter_{i}": term for i, term in enumerate(predicates)}
        qs = qs.annotate(**{name: Case(When(predicates[t], then=Value(True)), default=Value(False)) for name, t in flags.items()})
        # REST and exports preselect relations for serialization. Candidate
        # pages need their own narrower projection until membership is known.
        if self.candidate_related:
            qs = qs.select_related(None).select_related(*self.candidate_related)
        if self.candidate_fields:
            qs = qs.only(*self.candidate_fields)
        confirmed = set()
        if not ordered:
            # Postings are a small, ranked starting set. A selective term can
            # have dozens of indexed hits while evaluating a broad SQL operand
            # against every record (e.g. traversing JSON) is slow.
            # Check the original expression and scope, then continue the normal
            # plan for everything the index did not confirm.
            # Use the same key format and set for both
            # index readers so metadata/index overlap does not repeat SQL,
            # JSON checks or candidate subprocesses for an emitted row.
            text = tuple(dict.fromkeys(t for t in positive_terms(self.tree) if t in self.evidence and t.field in {"word", "literal"}))
            words = tuple(t for t in text if t.field == "word" and not has_uppercase(t.value))
            quick, narrow = self.indexed_bounds
            if not isinstance(quick, Q) and isinstance(narrow, Q) and isinstance(certain, Q):
                # An indexed restriction can be necessary without being
                # sufficient (e.g. author AND text). Check metadata for one
                # page of that small candidate stream before probing the index.
                quick = certain & Q(pk__in=self.witnesses(narrow)[:PAGE_SIZE])
            # Prefetch the index while checking one bounded metadata page.
            # Global metadata ranking must not hold ready index matches behind
            # a catalog scan; explicit column ordering takes the ordered path.
            sql_ready = threading.Event()
            sql_started = time.monotonic()
            postings = self.indexed_hits(stack, qs, flags, words, confirmed, sql_ready)
            sql_readers = []
            metadata_certain = metadata_possible = None
            candidate_scope = self.scope
            if text and isinstance(certain, Q):
                # Any JSON traversal can hold cheap SQL or ready index matches
                # behind a full scan. Cost bounds keep the affordable proofs
                # of each operator, including inside OR and NOT, and leave
                # expensive unknowns for candidate checks or independent scans.
                metadata_certain, metadata_possible = self._bounds(
                    self.tree,
                    self.sql,
                    self.indexed_evidence | self.evidence,
                    max_cost=(0, math.inf, math.inf),
                )
                candidate_scope = self.candidate_scope(self.complete_sql_predicate)
                if isinstance(metadata_certain, Q):
                    head = self.scope.order_by().values("pk")[:PAGE_SIZE]
                    candidates = self.scope.filter(pk__in=head).order_by()
                    candidates.query._candidate_row = True
                    for pk in self.ranked_metadata(text, metadata_certain, candidates):
                        confirmed.add(self.key(pk))
                        yield pk
                # A separate connection cannot see an enclosing transaction's
                # uncommitted rows. Otherwise SQL scans and index reads are
                # independent producers, with the same scope and proof bounds.
                if self.streaming and not connections[self.scope.db].in_atomic_block:
                    sql_readers = self.prefetch_matches(
                        stack,
                        sql_ready,
                        certain,
                        possible=metadata_possible,
                        cheap=metadata_certain,
                        candidate_scope=candidate_scope,
                    )
            elif isinstance(quick, Q):
                for pk in self.sql_rows(self.indexed_witnesses(quick)):
                    confirmed.add(self.key(pk))
                    yield pk
            for pk in postings:
                progressed = pk is not None
                if pk is not None and self.key(pk) not in confirmed:
                    confirmed.add(self.key(pk))
                    yield pk
                # Empty index pages are scheduling opportunities too. Ready
                # SQL proofs must not wait for a provider's entire posting set.
                for page in self.sql_pages(sql_readers):
                    progressed = True
                    for pk in page:
                        if self.key(pk) not in confirmed:
                            confirmed.add(self.key(pk))
                            yield pk
                if not progressed and self.active():
                    sql_ready.wait(0.1)
                sql_ready.clear()
            # Native postings establish cheap facts first. Only candidates
            # still unresolved after combining those facts need full SQL/JSON
            # verification, before the exhaustive catalog passes below.
            if self.hinted_ids:
                remaining = (pk for pk in self.hinted_ids if self.key(pk) not in confirmed)
                for batch in _pages(remaining):
                    if words and set(words) == self.exhausted_words:
                        # Reuse accumulated facts to check only unresolved SQL
                        # proofs. Annotating the original tree would rescan JSON
                        # for operands already established by native postings.
                        hits = self.confirm_postings([self.key(pk) for pk in batch])
                    else:
                        candidates = qs.filter(pk__in=batch).order_by()
                        candidates.query._candidate_row = True
                        rows = {row.pk: row for row in self.sql_rows(candidates)}
                        hits = self.page([rows[pk] for pk in batch if pk in rows], flags)
                    for pk in hits:
                        if self.key(pk) not in confirmed:
                            confirmed.add(self.key(pk))
                            yield pk
            if text and isinstance(certain, Q):
                parallel_sql = self.streaming and not connections[self.scope.db].in_atomic_block
                for page in self.sql_pages(sql_readers, ready=sql_ready, started=sql_started):
                    for pk in page:
                        if self.key(pk) not in confirmed:
                            confirmed.add(self.key(pk))
                            yield pk
                if not parallel_sql and isinstance(metadata_certain, Q):
                    for pk in self.ranked_metadata(text, metadata_certain, self.scope):
                        if self.key(pk) not in confirmed:
                            confirmed.add(self.key(pk))
                            yield pk
                # Complete deferred SQL proofs as well as cheap proofs. Index
                # candidates also check expensive predicates when required by
                # an AND, so changing discovery order does not lose matches.
                if not parallel_sql:
                    remaining = candidate_scope.order_by()
                    if isinstance(metadata_possible, Q):
                        remaining = remaining.filter(metadata_possible)
                    if isinstance(metadata_certain, Q):
                        remaining = remaining.exclude(metadata_certain)
                    rows = remaining.filter(certain).values_list("pk", flat=True)
                    activity = "json" if sql_predicate_cost(rows.query)[0] else "sql"
                    for pk in self.sql_rows(rows.iterator(chunk_size=1), activity=activity):
                        if not self.active():
                            return
                        if self.key(pk) not in confirmed:
                            confirmed.add(self.key(pk))
                            yield pk
                qs = qs.exclude(certain)
            if isinstance(certain, Q) and not text:
                # Each SQL witness is sufficient on its own. Do not repeat
                # expensive "possible" predicates, such as inspecting JSON keys.
                for pk in self.sql_rows(self.witnesses(certain).iterator(chunk_size=1)):
                    if not self.active():
                        return
                    if self.key(pk) not in confirmed:
                        if self.extra_hits:
                            confirmed.add(self.key(pk))
                        yield pk
                if self.extra_hits:
                    yield from self.extra_hits(confirmed)
                    return
                qs = qs.exclude(certain)
            if words and set(words) == self.exhausted_words:
                # All SQL proofs were streamed above. In a positive expression
                # every further match must have a posting for at least one word.
                # The last contributing posting checks the full expression. A
                # negative or unenumerated operand still needs candidate checks.
                # Exhaustion does not certify that every record was indexed.
                self.partial = True
                return
        for offset, page in self.candidate_pages(qs):
            # Unordered SQL proofs have already streamed. If file verification
            # is all that remains, stop paging the DB once its budget is spent.
            if (
                not ordered
                and self.scan_deadline is not None
                and (not self.scan_available() or (self.backend_handshake is False and not self.fallback_candidates))
                and not any(term.field in self.scan_exempt_fields for term in self.terms)
            ):
                self.partial = True
                break
            # A short final DB page gives an exact denominator for free. Never
            # issue a COUNT or walk a second cursor just to animate the toolbar.
            if self.progress and len(page) < PAGE_SIZE:
                self.progress.total = offset + len(page)
            # Both sets are already in memory. A NOT IN of every previous
            # hit would rebind the entire stream for each fallback page.
            # Advance the cursor on the original page even if all rows were
            # checked above, so later file-only matches remain reachable.
            candidates = page if ordered else [row for row in page if row.pk not in self.hinted_ids and self.key(row.pk) not in confirmed]
            hits = self.page(candidates, flags, offset=offset)
            if ordered:
                matched = set(hits)
                yield from (row.pk for row in page if row.pk in matched)
            else:
                yield from hits
            if self.progress:
                self.progress.checked = offset + len(page)
            if self.streaming and len(page) == PAGE_SIZE and (cache := getattr(self, "page_cache", None)):
                cache.clear()

    def indexed_hits(self, stack, qs, flags, words, confirmed, ready_event):
        if not words or not self.backend or self.backend.config.search_scan or self.index is None:
            return ()
        pages = getattr(self.index, "search_word_pages", None)
        if not (
            pages
            and self.streaming
            and set(self.terms).difference(self.sql) == set(words)
            and not any(term in words for term in positive_terms(self.tree, negated=True))
        ):
            # Non-enumerable and negative branches still require candidate
            # verification. Retain their bounded native or command hints.
            return chain.from_iterable(self.word_postings(qs, flags, word, 500 // len(words), confirmed) for word in words)

        remaining = iter(words)
        pending = {}
        started = {}
        handshake = []

        def observed_handshake(connected):
            # The index worker only records its socket wait. Unrelated SQL
            # between prefetch and consumption must not use the fallback budget.
            assert self.backend_started is not None
            handshake.append((connected, time.monotonic() - self.backend_started))

        def start_word():
            word = next(remaining, None)
            if word is None:
                return
            native = pages
            options = {"environ": self.env, "timeout": self.timeout}
            if (
                self.backend_started is None
                and self.search_fallback
                and (observed := getattr(self.index, "search_word_pages_with_availability", None))
            ):
                self.backend_started = time.monotonic()
                native = observed
                options["observe"] = observed_handshake
            pending[word] = stack.enter_context(prefetch_pages(native(word.value, **options), ready_event))
            started[word] = time.monotonic()

        # Give every operand one pending page; the shared executor bounds
        # actual concurrency. A third AND operand must not wait for either
        # broad sibling to exhaust its posting list before contributing proof.
        for _ in words:
            start_word()

        def matches():
            while pending and self.active() and self.backend_handshake is not False:
                ready = []
                for word, iterator in tuple(pending.items()):
                    if not self.active():
                        return
                    try:
                        with self.phase("provider", self.backend.name, timeout=self.timeout, started=started[word]):
                            try:
                                page = next(iterator, None)
                            finally:
                                if handshake:
                                    connected, elapsed = handshake.pop()
                                    self.backend_started = time.monotonic() - elapsed
                                    self.observe_backend(connected)
                    except (ImportError, OSError, ValueError, TypeError, KeyError, SubprocessError, RuntimeError):
                        logger.warning("Search postings unavailable", exc_info=True)
                    else:
                        if page is not None:
                            if page:
                                started[word] = time.monotonic()
                            ids = dict.fromkeys(pk for item in page if (pk := self.normalize(item)) is not None and pk not in confirmed)
                            # Combine both ready posting pages before checking
                            # candidates. An AND already proved by the index
                            # must not traverse JSON to rediscover its sibling.
                            self.word_hits[word].update(ids)
                            ready.append((word, ids))
                            continue
                        if self.backend_handshake is not False:
                            self.exhausted_words.add(word)
                    del pending[word]
                    del started[word]
                    if self.backend_handshake is not False:
                        start_word()
                for word, ids in ready:
                    for batch in _pages(pk for pk in ids if pk not in confirmed):
                        yield from self.confirm_postings(batch, word)
                if pending:
                    # The caller waits for either SQL or the next index page.
                    # Keep the oldest pending page's actual deadline visible
                    # across that wait, not the start time of the SQL scan.
                    with self.phase("provider", self.backend.name, timeout=self.timeout, started=min(started.values())):
                        yield None

        return matches()

    def word_postings(self, qs, flags, word, limit, confirmed):
        if not self.active():
            return
        timeout = self.timeout if self.streaming else max(0.01, self.deadline - time.monotonic())
        # Some providers can answer a word in one cheap call inside the web
        # worker. Its positives need no second subprocess to verify the same
        # term. Legacy search commands supply hints for candidate verification.
        lookup = getattr(self.index, "search_word_hits", None)
        options = {"environ": self.env, "timeout": timeout}
        if self.backend_handshake is False:
            return
        # Observe the existing first lookup, never a separate probe or a
        # substitute for complete pages. A subsequent error is not downtime.
        if (
            self.backend_started is None
            and self.search_fallback
            and (observed := getattr(self.index, "search_word_hits_with_availability", None))
        ):
            self.backend_started = time.monotonic()
            options["observe"] = self.observe_backend
            lookup = observed
        postings = None
        if lookup:
            try:
                with self.phase("provider", self.backend.name, timeout=timeout):
                    postings = lookup(word.value, **options)
            except (ImportError, OSError, RuntimeError, ValueError) as err:
                logger.warning("In-process search unavailable: %s", type(err).__name__)
        confirmed_word = postings is not None
        if not self.active():
            return
        if postings is None:
            postings = self.content_ids(word, timeout)
            if postings is None:
                return
        if self.progress:
            postings = self.progress.reading(postings, "provider", self.backend.name, timeout=timeout)
        visited = set()
        try:
            bounded = islice(postings, limit)
            # Start verifying a handful before decoding all the output-file
            # metadata for a full index page. Command-only providers retain
            # larger batches to amortize their candidate subprocess startup.
            first = tuple(islice(bounded, 8)) if confirmed_word else ()
            batches = _pages(bounded)
            if first:
                batches = chain((first,), batches)
            for batch in batches:
                ids = dict.fromkeys(
                    pk for item in batch if (pk := self.normalize(item)) is not None and pk not in visited and pk not in confirmed
                )
                visited.update(ids)
                if confirmed_word:
                    yield from self.confirm_postings(ids, word)
                else:
                    by_id = {self.key(row.pk): row for row in self.sql_rows(qs.select_related(None).only("pk").filter(pk__in=ids))}
                    self.hinted_ids.update(dict.fromkeys(by_id[pk].pk for pk in ids if pk in by_id))
                    yield from self.page([by_id[pk] for pk in ids if pk in by_id], flags, index_only=True)
                if not self.active():
                    break
        except (ImportError, OSError, ValueError, TypeError, KeyError, SubprocessError, RuntimeError) as err:
            stderr = getattr(err, "stderr", "") or ""
            if isinstance(stderr, bytes):
                stderr = stderr.decode(errors="replace")
            logger.warning("Search postings unavailable: %s\n%s", err, stderr, exc_info=True)
        finally:
            if close := getattr(postings, "close", None):
                close()

    def page(self, page, flags, *, index_only=False, offset=None):
        pending, rows = {}, {}
        for row in page:
            pk = self.key(row.pk)
            values = {term: getattr(row, name) for name, term in flags.items() if term in self.sql or getattr(row, name)}
            values.update((term, True) for term, ids in self.word_hits.items() if pk in ids)
            expr = simplify(self.tree, values)
            if expr is True:
                yield row.pk
            elif expr is not False:
                rows[pk], pending[pk] = row, expr
        # Only the final candidate pass advances the counter. Index hints and
        # nested source lookups can revisit a row or use a different scope.
        unchecked = set(pending) if self.progress and offset is not None else None

        def checked(pk=None):
            if unchecked is not None and offset is not None and self.progress is not None:
                unchecked.discard(pk)
                self.progress.checked = offset + len(page) - len(unchecked)

        checked()
        if not pending or not self.active():
            self.partial |= bool(pending)
            return
        # Different OR branches can leave different expensive operands for
        # different rows. Only ask about predicates that could affect each row.
        groups = defaultdict(dict)
        for pk, expr in pending.items():
            # An exhausted native stream already supplied every available
            # positive for this operand. Re-running its candidate command
            # cannot add evidence; absence still remains unknown, never false.
            required = tuple(dict.fromkeys(t for t in leaves(expr) if t.field in {"word", "literal"} and t not in self.exhausted_words))
            if required:
                groups[required][pk] = rows[pk]
        ranked = []
        for terms, batch in groups.items():
            backend = self.backend
            if self.backend_handshake is False:
                self.partial = True
                if index_only or not self.fallback_candidates or not self.scan_available():
                    continue
                backend = self.search_fallback
                batch = dict(islice(batch.items(), self.fallback_candidates))
                self.fallback_candidates -= len(batch)
            if not backend:
                continue
            try:
                for pk, answers, scores in self.provider(backend, terms, batch):
                    if pk not in pending:
                        continue
                    checked(pk)
                    expr = simplify(pending[pk], answers)
                    if isinstance(expr, bool):
                        del pending[pk]
                        if expr:
                            ranked.append((sum(scores.get(t, 0) for t in answers if answers[t]), rows[pk].pk))
                    else:
                        pending[pk] = expr
            except (OSError, ValueError, TypeError, KeyError, SubprocessError, RuntimeError) as err:
                if self.streaming:
                    raise
                stderr = getattr(err, "stderr", "") or ""
                if isinstance(stderr, bytes):
                    stderr = stderr.decode(errors="replace")
                logger.warning("Search provider %s unavailable: %s\n%s", backend.name, err, stderr, exc_info=True)
        # Reorder only confirmed hits in this index page. Never hold file
        # hits for ranking or move a result the browser already received.
        yield from (pk for _, pk in sorted(ranked, key=lambda match: -match[0]))
        if index_only:
            # Unknowns remain eligible for verification in the regular
            # page pass. Do not start disk I/O while delivering index hits.
            return
        if self.remaining_hits:
            yield from self.remaining_hits(rows, pending, checked)
        self.partial |= bool(pending)
