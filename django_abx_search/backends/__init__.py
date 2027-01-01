import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from contextvars import copy_context
from itertools import islice
from uuid import UUID

from django.db import connections
from django.db.models import Case, Expression, F, IntegerField, Q, QuerySet, UUIDField, Value, When
from django.db.models.expressions import RawSQL

MAX_SEARCH_RANK_IDS = 500
INDEX_READERS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="search-index")


# api: ignore
def normalize_uuid(value) -> str | None:
    """Return a compact UUID string from a search provider result."""
    if isinstance(value, UUID):
        return value.hex
    value = str(value).strip().lower().replace("-", "")
    if len(value) != 32 or any(char not in "0123456789abcdef" for char in value):
        return None
    return value


def normalize_search_backend_name(backend_name: str | None) -> str:
    # Return a lowercase backend name with spaces trimmed and hyphens replaced by underscores. `None` becomes an empty string.
    return (backend_name or "").strip().lower().replace("-", "_")


def get_available_backends(backends, config) -> dict:
    # Return enabled search providers by name, in registration order.

    # Providers that scan every record are eligible only when all indexed providers are disabled and any
    # configured engine is registered.
    # Only configuration can permit a scan. An unreachable index, an empty
    # response or a provider missing after an upgrade must never trigger one.
    selected = normalize_search_backend_name(config.get("SEARCH_BACKEND_ENGINE"))
    missing = bool(selected and selected not in backends)
    # Explicit search modes select directly from this mapping, so an inactive
    # index must be absent even when another backend is the default.
    enabled = {name: p for name, p in backends.items() if config.get(p.enabled_key, True)}
    if missing or any(not p.config.search_scan for p in enabled.values()):
        return {name: p for name, p in enabled.items() if not p.config.search_scan}
    return enabled


def get_backend(backends, config):
    """Call once per search to select a provider from the mapping of names to backends.

    The enabled provider named by `SEARCH_BACKEND_ENGINE` takes priority, followed by registration
    order. Scans are excluded when an indexed provider is enabled or the configured provider is missing.
    Returns `None` if no provider qualifies.
    """
    backends = get_available_backends(backends, config)
    selected = backends.get(normalize_search_backend_name(config.get("SEARCH_BACKEND_ENGINE")))
    return selected if selected is not None else next(iter(backends.values()), None)


def iter_backend_content_ids(backend, query, *, environ, timeout, stop_event=None, paginate_words=False, progress=None, backend_name=None):
    """Pass the selected backend and search text to get an iterator of matching record IDs. A provider that
    cannot run this query returns no iterator (`None`).

    The backend receives your environment and timeout in seconds. For a single word,
    `paginate_words=True` and a cancellation event also support providers that implement
    `search_word_pages`.
    """
    search = getattr(backend, "search_content_ids", None)
    if search is not None:
        return search(query, environ=environ, timeout=timeout, stop_event=stop_event)

    if paginate_words and stop_event is not None and (pages := getattr(backend, "search_word_pages", None)) and len(query.split()) == 1:
        # A page may contain many hits. Check cancellation and the remaining
        # budget before fetching each subsequent page from the backend.
        def word_ids():
            deadline = time.monotonic() + timeout
            first_trace = getattr(progress, "first_result_trace", None)
            options = {"environ": environ, "timeout": timeout}
            native_pages = pages
            if (
                progress is not None
                and first_trace is not None
                and (observed := getattr(backend, "search_word_pages_with_availability", None))
            ):
                native_pages = observed
                mark = progress.mark_first_result
                options["observe"] = lambda connected: mark(
                    "native_handshake" if connected else "native_unavailable",
                )
            with closing(native_pages(query, **options)) as results:
                while not stop_event.is_set():
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"{backend_name or backend.name} search exceeded {timeout}s")
                    if first_trace is None or progress is None:
                        page = next(results, None)
                    else:
                        progress.mark_first_result("native_page_started")
                        cpu_started = time.thread_time_ns()
                        try:
                            page = next(results, None)
                        finally:
                            first_trace["native_page_cpu_ns"] = time.thread_time_ns() - cpu_started
                            progress.mark_first_result("native_page_returned")
                        first_trace = None
                    if page is None:
                        return
                    yield from page

        return word_ids()
    return None


def iter_query_search_ids(ids, *, max_results=None):
    """Wrap a provider’s result iterator to keep only distinct IDs in discovery order. The wrapper closes the
    source when exhausted, closed or stopped at `max_results`.
    """
    seen = set()
    try:
        for result_id in ids:
            if result_id not in seen:
                seen.add(result_id)
                yield result_id
                if max_results and len(seen) >= max_results:
                    break
    finally:
        ids.close()


@contextmanager
def prefetch_pages(pages, ready):
    # Keep at most one native page ahead. A paused SQL cursor or disconnected
    # browser never leaves a producer blocked on a full queue.
    iterator = iter(pages)
    future = INDEX_READERS.submit(copy_context().run, next, iterator, None)
    future.add_done_callback(lambda _: ready.set())

    def read():
        nonlocal future
        while True:
            if not future.done():
                # Yield control when another producer is ready, including a
                # SQL match while this socket is stalled. Empty batches carry
                # no evidence and are never published as search results.
                yield ()
                continue
            page = future.result()
            if page is None:
                return
            future = INDEX_READERS.submit(copy_context().run, next, iterator, None)
            future.add_done_callback(lambda _: ready.set())
            yield page

    try:
        yield read()
    finally:
        future.cancel()
        # Socket reads have a provider timeout. Do not stall a cancelled
        # request waiting for it, or close a generator while next() is running.
        if close := getattr(iterator, "close", None):
            future.add_done_callback(lambda _: close())


def ranked_page_ids(scope, ids, *, start, size, normalize=None):
    """Use this in a list view to display ranked search results. It checks IDs against the user’s `scope`
    queryset and returns up to `size` primary keys after skipping `start` visible matches.
    """
    page = []
    iterator = iter(ids)
    while batch := tuple(islice(iterator, min(512, max(16, size)))):
        valid = {(normalize(pk) if normalize else pk): pk for pk in scope.filter(pk__in=batch).order_by().values_list("pk", flat=True)}
        for result_id in batch:
            if result_id not in valid:
                continue
            if start:
                start -= 1
                continue
            page.append(valid[result_id])
            if len(page) == size:
                return page
    return page


def iter_filtered_search_result_ids(iterator, queryset, *, normalize=None, batch_size=512, flush_max_delay=0.05):
    """Use this before displaying a stream of results from an external index. It checks the IDs against a
    queryset the user may see and yields each visible ID once in provider order.
    """
    # Sparse results should not wait for a full batch before reaching the browser.
    batch = []
    seen = set()
    queued = set()
    last_flush_at = 0.0

    def flush_batch():
        nonlocal batch, queued, last_flush_at
        if not batch:
            return
        batch_ids = batch
        batch = []
        queued = set()
        last_flush_at = time.monotonic()
        valid = {(normalize(pk) if normalize else pk) for pk in queryset.filter(pk__in=batch_ids).order_by().values_list("pk", flat=True)}
        for result_id in batch_ids:
            if result_id in valid and result_id not in seen:
                seen.add(result_id)
                yield result_id

    for result_id in iterator:
        if normalize:
            result_id = normalize(result_id)
        if result_id is None or result_id in seen or result_id in queued:
            continue
        batch.append(result_id)
        queued.add(result_id)
        if not seen or len(batch) >= batch_size or time.monotonic() - last_flush_at >= flush_max_delay:
            yield from flush_batch()
    if batch:
        yield from flush_batch()


class _CachedSearchRank(Expression):
    # Only compile the full rank when SQL needs it for ordering.

    def __init__(self, ids):
        super().__init__(output_field=IntegerField())
        self.ids = tuple(ids)

    def as_sql(self, compiler, connection):
        if len(self.ids) > MAX_SEARCH_RANK_IDS and isinstance(compiler.query.model._meta.pk, UUIDField):
            # Bulk actions can consume the complete ranked queryset. Avoid
            # generating two parameters and a WHEN branch per result there.
            pk, _ = compiler.compile(F("pk").resolve_expression(compiler.query))
            if connection.vendor == "sqlite":
                # Materialize once so SQLite can look up the ordinal by UUID
                # rather than parsing the entire array for each row.
                field = compiler.query.model._meta.pk
                hint = "MATERIALIZED" if connection.get_database_version() >= (3, 35) else ""
                return (
                    f"(WITH ranks AS {hint} (SELECT value, key FROM json_each(%s)) SELECT key FROM ranks WHERE value = {pk})",
                    [json.dumps([field.get_db_prep_value(value, connection) for value in self.ids])],
                )
            if connection.vendor == "postgresql":
                return f"array_position(%s::uuid[], {pk}) - 1", [list(self.ids)]
        rank = Case(
            *(When(pk=pk, then=Value(index)) for index, pk in enumerate(self.ids)),
            output_field=self.output_field,
        )
        return compiler.compile(rank.resolve_expression(compiler.query))


def filter_search_ids(scope, ids, *, ranked=False):
    """An index can include records outside the current user’s collection. Apply its IDs to the queryset the user
    may see, keeping the engine’s ranking.

    ```python
    from django_abx_search.backends import filter_search_ids

    matches = filter_search_ids(books, ids, ranked=True).order_by("search_rank")
    ```

    ![The author filter keeps three of four IDs in the order the index returned them](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/backends/ranked.png)

    - `iter_query_search_ids` removes duplicates before applying a result limit.
    - `ranked_page_ids` counts visible matches when skipping to a page.
    - `prioritize_metadata_matches` combines metadata and full-text matches. With up to 500 IDs per search, it
      can put title and author matches first.
    """
    if ranked:
        scope = scope.alias(search_rank=_CachedSearchRank(ids))
    # A provider supplies IDs, not a SQL predicate. For a large set, expose it
    # as a relation with one binding instead of one placeholder per match.
    if len(ids) > MAX_SEARCH_RANK_IDS and isinstance(scope.model._meta.pk, UUIDField):
        vendor = connections[scope.db].vendor
        if vendor == "sqlite":
            compact = [scope.model._meta.pk.get_db_prep_value(pk, connections[scope.db]) for pk in ids]
            ids = RawSQL("SELECT value FROM json_each(%s)", (json.dumps(compact),), output_field=scope.model._meta.pk)
        elif vendor == "postgresql":
            ids = RawSQL("SELECT unnest(%s::uuid[])", (list(ids),), output_field=scope.model._meta.pk)
    return scope.filter(pk__in=ids)


def prioritize_metadata_matches(
    base_queryset: QuerySet,
    metadata_queryset: QuerySet,
    fulltext_queryset: QuerySet,
    *,
    ordering: list[str] | tuple[str, ...] | None = None,
) -> QuerySet:
    """Combine matches from metadata and full-text search within one queryset.

    Pass `ordering` to sort metadata matches first, then use those fields to break ties.
    This reads up to 501 IDs from each search immediately. For large result sets Django
    uses subqueries and applies the requested ordering without a rank.
    """
    metadata_ids = list(metadata_queryset.values_list("pk", flat=True).distinct()[: MAX_SEARCH_RANK_IDS + 1])
    metadata_id_set = set(metadata_ids)
    fulltext_ids = [
        pk for pk in fulltext_queryset.values_list("pk", flat=True).distinct()[: MAX_SEARCH_RANK_IDS + 1] if pk not in metadata_id_set
    ]
    if not metadata_ids and not fulltext_ids:
        return base_queryset.none()

    if any(len(ids) > MAX_SEARCH_RANK_IDS for ids in (metadata_ids, fulltext_ids)):
        search_filter = Q()
        if metadata_ids:
            search_filter |= Q(pk__in=metadata_queryset.values("pk").distinct())
        if fulltext_ids:
            search_filter |= Q(pk__in=fulltext_queryset.values("pk").distinct())
        qs = base_queryset.filter(search_filter)
        if ordering is not None:
            qs = qs.order_by(*ordering)
        return qs.distinct()

    qs = base_queryset.filter(pk__in=[*metadata_ids, *fulltext_ids]).annotate(
        search_rank=Case(
            When(pk__in=metadata_ids, then=Value(0)),
            When(pk__in=fulltext_ids, then=Value(1)),
            default=Value(2),
            output_field=IntegerField(),
        ),
    )

    if ordering is not None:
        qs = qs.order_by("search_rank", *ordering)

    return qs.distinct()
