import asyncio
import hashlib
import json
import threading
import time
from contextlib import ExitStack, contextmanager
from contextvars import copy_context
from copy import copy
from dataclasses import dataclass
from queue import Empty, Full, Queue
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from django.core.cache import caches
from django.db import close_old_connections, connections
from django.http import HttpResponse, QueryDict, StreamingHttpResponse
from django.urls import resolve

from .progress import SearchProgress

SEARCH_RESULT_CACHE_TTL = 60
STREAM_PADDING = " " * 4096


class IncompleteSearch(Exception):
    """Raise this from your result iterator when it stops before checking all records. The stream marks the
    cached IDs as partial so later requests can avoid treating them as a complete selection.
    """


def search_cache_key(path: str, params: QueryDict, *, prefix: str, scope: dict, exclude=()) -> str:
    """Share search membership across presentation options within one access scope."""
    # Sort names only. Repeated values can be order-sensitive even when the
    # order of unrelated filters makes no difference to the result.
    filters = sorted((key, values) for key, values in params.lists() if key not in exclude)
    payload = json.dumps({**scope, "path": path, "params": filters}, sort_keys=True)
    return prefix + hashlib.sha256(payload.encode()).hexdigest()


def sql_page_key(request, url: str, token: str, *, prefix: str) -> str:
    # A page belongs to one search, user, sort, and submission. Never put
    # bounded IDs in the membership cache shared by exports or other pages.
    target = urlsplit(url)
    scope = sorted(QueryDict(target.query).lists())
    payload = json.dumps([str(request.user.pk), target.path, scope, token])
    return prefix + hashlib.sha256(payload.encode()).hexdigest()


def search_state(request, key, *, cache_alias="default", generation_header="X-Search-Generation"):
    """Call from a later request to read the matching IDs and the `done` and `partial` flags saved by `search_stream_response`.

    Use the same cache key. The request header selects a specific run, otherwise the latest run is used.
    Missing or expired results return `None`. Check the user’s access again before acting on the IDs.
    """
    cache = caches[cache_alias]
    generation = request.headers.get(generation_header) or cache.get(key)
    if not isinstance(generation, str) or len(generation) != 32 or not all(c in "0123456789abcdef" for c in generation):
        return None
    return cache.get(f"{key}:{generation}")


class SearchResultCache:
    """Publish matching IDs and counts for a single search generation. A superseded worker cannot replace the newer results."""

    def __init__(self, cache_key, generation, *, cache_alias="default"):
        self.cache = caches[cache_alias]
        self.cache_key = cache_key
        self.generation = generation
        self.state_key = f"{cache_key}:{generation}"
        self.last_cached_at = time.monotonic()
        self.cached_generation = None

    async def publish(self):
        await self.update([], False, False)
        await self.cache.aset(self.cache_key, self.generation, timeout=None)

    async def update(self, ids, done, partial, total=None):
        version = (len(ids), done, partial, total)
        if self.cached_generation == version and not self.refresh_due(time.monotonic()):
            return
        state = {"ids": ids, "done": done, "partial": partial}
        if total is not None:
            state["count"] = total
        await asyncio.to_thread(self.cache.set, self.state_key, state, SEARCH_RESULT_CACHE_TTL)
        self.cached_generation = version
        self.last_cached_at = time.monotonic()

    def refresh_due(self, now):
        return now - self.last_cached_at >= SEARCH_RESULT_CACHE_TTL / 2


def search_fragment_due(
    count, done, *, now, page_size, requested_sort, fragment_count, fragment_at, page_filled, indexed_match=False, page_token=None
):
    # Send a preview before batching updates. A late sorted hit can still alter the page.
    added = count - fragment_count
    needs_preview = not fragment_at and bool(count or indexed_match) and not done
    page_ready = bool(count) and fragment_count < page_size + 1 <= count
    revised_sort_page = not requested_sort or fragment_count < page_size or added >= page_size
    needs_rows = not page_filled and bool(added) and revised_sort_page and (page_ready or now - fragment_at >= 0.3)
    needs_final = done and (not page_token or not fragment_count or bool(added))
    return needs_preview, needs_preview or needs_rows or needs_final


@contextmanager
def search_worker(produce, *, using: str | None = "default", progress=None, thread_name="search", stream_max_delay=0.05):
    """Run produce(stop_event, emit) while the HTTP response consumes bounded batches."""
    queue = Queue(maxsize=256)
    stop_event = threading.Event()

    def emit(item):
        while not stop_event.is_set():
            try:
                queue.put(item, timeout=0.1)
                return
            except Full:
                continue

    def next_batch(limit=None):
        # A producer may find several rows then block on remote storage.
        # Flush on the consumer clock even when no next match arrives.
        batch = []
        try:
            batch.append(queue.get(timeout=stream_max_delay))
            while len(batch) < (limit or queue.maxsize):
                batch.append(queue.get_nowait())
        except Empty:
            pass
        return batch

    def run_search():
        db = raw_sqlite = None
        try:
            close_old_connections()
            with ExitStack() as stack:
                if progress:
                    stack.enter_context(progress.phase("matching"))
                if using is not None:
                    db = connections[using]
                    if progress:
                        progress.database = db.display_name
                        stack.enter_context(db.execute_wrapper(progress.sql))
                    if db.vendor == "sqlite":
                        # A replaced search may still be inside one long SQL scan
                        # with no rows to yield. Stop that worker's own statement
                        # as soon as the HTTP stream disconnects.
                        db.ensure_connection()
                        raw_sqlite = db.connection
                        raw_sqlite.set_progress_handler(stop_event.is_set, 10_000)
                produce(stop_event, emit)
        except BaseException as err:  # noqa: BLE001 - re-raised by the HTTP consumer
            emit(err)
        finally:
            if raw_sqlite is not None and db is not None and db.connection is raw_sqlite:
                raw_sqlite.set_progress_handler(None, 0)
            close_old_connections()
            emit(None)

    try:
        # Preserve the streaming request's context through SQL and filesystem
        # search, so its work stays attached to the requesting user and trace.
        threading.Thread(target=copy_context().run, args=(run_search,), name=thread_name, daemon=True).start()
        yield next_batch
    finally:
        stop_event.set()


@dataclass(frozen=True)
class SearchPreview:
    """Yield a primary key while its final position is still unknown so the browser can show an early match."""

    pk: object


@dataclass(frozen=True)
class SearchCount:
    """Yield the exact total when the result iterator returns IDs for only one page."""

    total: int


def render_search_fragment(
    request, url, *, phase, cursor, generation, allowed_paths, header_prefix="X-Search-", page_token=None, refresh_user=False
):
    # Render an allowed Django list view with the search request and return its HTML and search headers.

    """Use `allowed_paths` to restrict which local views can run. An unlisted path or a response without a
    renderable page returns `None`.
    """
    target = urlsplit(url)
    # The browser supplies the target URL. Only dispatch to the host's list views.
    if target.path not in allowed_paths:
        return None
    fragment = copy(request)
    fragment.path = fragment.path_info = target.path
    fragment.GET = QueryDict(target.query)
    prefix = "HTTP_" + header_prefix.upper().replace("-", "_")
    fragment.META = {
        **request.META,
        "QUERY_STRING": target.query,
        "PATH_INFO": target.path,
        "HTTP_X_REQUESTED_WITH": "XMLHttpRequest",
        prefix + "GENERATION": generation,
        prefix + "FRAGMENT": phase,
        prefix + "ROWS": str(cursor),
        prefix + "PAGE": page_token or "",
    }
    fragment.__dict__.pop("headers", None)
    match = fragment.resolver_match = resolve(target.path)
    if refresh_user:
        from django.contrib.auth.middleware import AuthenticationMiddleware
        from django.contrib.sessions.middleware import SessionMiddleware

        # Recheck the session on each fragment, including after a long search.
        fragment.__dict__.pop("_cached_user", None)
        fragment.__dict__.pop("_acached_user", None)
        SessionMiddleware(lambda request: HttpResponse()).process_request(fragment)
        AuthenticationMiddleware(lambda request: HttpResponse()).process_request(fragment)
    response = match.func(fragment, *match.args, **match.kwargs)
    if response.status_code != 200 or not hasattr(response, "render"):
        return None
    response.render()
    return {
        "html": response.content.decode(response.charset),
        "headers": {k: v for k, v in response.items() if k.startswith(header_prefix)},
    }


def _stream_response(content, header_prefix, generation, page_token=None):
    response = StreamingHttpResponse(content, content_type="text/plain")
    response["Cache-Control"] = "private, no-store"
    response[header_prefix + "Generation"] = generation
    if page_token:
        response[header_prefix + "Page"] = page_token
    response["X-Accel-Buffering"] = "no"
    return response


def external_search_stream_response(
    iter_external_results,
    *,
    render_fragment,
    progress=None,
    thread_name="search",
    header_prefix="X-Search-",
    generation=None,
    error_message="Could not load search results",
):
    """Return this response from a Django view to show results that come from an external service and have no local IDs.

    The worker calls `iter_external_results(stop_event=...)`. Your `render_fragment` function receives
    batches as `external` and returns HTML for the browser. These records stay out of the cached
    selection.
    """

    def produce(stop_event, emit):
        for row in iter_external_results(stop_event=stop_event):
            if stop_event.is_set():
                break
            emit(row)

    async def records():
        count = 0
        with search_worker(produce, using=None, progress=progress, thread_name=thread_name) as next_batch:
            yield "0" + STREAM_PADDING + "\n"
            # Remote results have no local ID scan to sample. Report the wait
            # before the first server replies, including searches with no hits.
            if progress:
                yield 'work {"phase":"external"}\n'
            while True:
                batch = await asyncio.to_thread(next_batch, 1 if not count else 8)
                done = bool(batch and batch[-1] is None)
                if done:
                    batch.pop()
                for item in batch:
                    if isinstance(item, BaseException):
                        raise item
                if done or batch:
                    if done and progress:
                        yield 'work {"phase":"rendering"}\n'
                    fragment = await asyncio.to_thread(render_fragment, "rows", count, external=batch)
                    if not fragment:
                        yield f"error {error_message}\n"
                        return
                    count += len(batch)
                    yield "rows " + json.dumps({"count": count, "done": done, **fragment}) + "\n"
                if done:
                    return

    return _stream_response(records(), header_prefix, generation or uuid4().hex)


def search_stream_response(
    iter_search_result_ids,
    *,
    cache_key,
    render_fragment=None,
    progress: SearchProgress | None = None,
    page_size=100,
    requested_sort=False,
    using="default",
    cache_alias="default",
    thread_name="search",
    header_prefix="X-Search-",
    generation=None,
    page_token=None,
    preview_only=False,
    batch_progress=None,
    trace=None,
    on_close=None,
    extra_results=None,
):
    """Return [`search_stream_response`](django_abx_search/stream/__init__.py) from a Django view served over ASGI. Pass an iterator that yields matching IDs and checks the cancellation event when the browser disconnects.

    - **Live rows** · Pass `render_fragment` and `progress=SearchProgress()` to send HTML and counts together.
      Yield `SearchPreview(pk)` while sorting or `SearchCount(total)` when the total is already known.
    - **Progress** · [`SearchProgress`](django_abx_search/stream/progress.py) reports the current step, provider and number of records checked.
    - **Remote records** · Use `external_search_stream_response` for a remote catalog or `extra_results` to
      append related rows separately from the local selection.
    - **Bulk actions** · Use a cache key specific to the user, query, sort order and filters.
      `search_state(request, key)` returns matching IDs and completion flags for 60 seconds after each update.
      Check current access and completion before acting on all matches.
    """
    generation = generation or uuid4().hex

    async def result_ids():
        seen = set()
        ids = []
        total = None
        last_sent = 0
        last_sent_at = time.monotonic()
        stream_max_delay = 0.05
        cache = SearchResultCache(cache_key, generation, cache_alias=cache_alias)
        scan_partial = False
        await cache.publish()

        def render(phase, cursor, done=False, indexed_match=None):
            try:
                assert render_fragment is not None
                return render_fragment(phase, cursor, ids, done=done, indexed_match=indexed_match)
            finally:
                close_old_connections()

        def produce(stop_event, emit):
            nonlocal scan_partial
            iterator = None
            try:
                iterator = iter_search_result_ids(stop_event)
                for result_id in iterator:
                    if stop_event.is_set():
                        break
                    # Integer and UUID primary keys are ordinary results. Keep
                    # previews and totals out of membership and selection state.
                    if isinstance(result_id, (SearchPreview, SearchCount)):
                        emit(result_id)
                        continue
                    if result_id is None or result_id in seen:
                        continue
                    if trace and not seen:
                        trace("scoped_id_queued")
                    seen.add(result_id)
                    emit(result_id)
            except IncompleteSearch:
                # The preview remains useful, but its IDs must never become
                # authoritative for a later select-across POST.
                scan_partial = True
            finally:
                if iterator is not None:
                    try:
                        iterator.close()
                    except AttributeError:
                        pass

        stream_fragments = render_fragment is not None and not preview_only
        fragment_count = fragment_at = 0
        cursor = "start"
        page_filled = False
        with ExitStack() as stack:
            if on_close:
                stack.callback(on_close)
            next_batch = stack.enter_context(
                search_worker(
                    produce,
                    using=using,
                    progress=progress,
                    thread_name=thread_name,
                    stream_max_delay=stream_max_delay,
                )
            )
            yield f"0{STREAM_PADDING}\n"
            heartbeat = time.monotonic()
            last_work, work_sent_at = None, 0
            last_wait = None
            while True:
                done = False
                indexed_match = None
                # Publish the first row on its own before batching the rest,
                # even when a fast producer already filled the queue.
                for item in await asyncio.to_thread(next_batch, 1 if not last_sent else None):
                    if isinstance(item, BaseException):
                        raise item
                    if item is None:
                        done = True
                    elif isinstance(item, SearchPreview):
                        indexed_match = item.pk
                    elif isinstance(item, SearchCount):
                        total = item.total
                    else:
                        if trace and not ids:
                            trace("scoped_id_dequeued")
                        ids.append(item)
                now = time.monotonic()
                if cache.refresh_due(now):
                    await cache.update(ids, False, scan_partial, total)
                needs_preview = fragment_due = False
                if stream_fragments:
                    needs_preview, fragment_due = search_fragment_due(
                        len(ids),
                        done,
                        now=now,
                        page_size=page_size,
                        requested_sort=requested_sort,
                        fragment_count=fragment_count,
                        fragment_at=fragment_at,
                        page_filled=page_filled,
                        indexed_match=indexed_match is not None,
                        page_token=page_token,
                    )
                if fragment_due or done or (len(ids) != last_sent and (not last_sent or now - last_sent_at >= stream_max_delay)):
                    await cache.update(ids, done, scan_partial, total)
                    first_count = not last_sent and bool(ids)
                    count_line = None
                    count = total if total is not None else len(ids)
                    if count != last_sent:
                        last_sent, last_sent_at = count, now
                        count_line = f"{last_sent}{STREAM_PADDING}\n"
                    if stream_fragments and count_line is not None:
                        if trace and first_count:
                            trace("first_count")
                        yield count_line
                    if fragment_due:
                        if done or (needs_preview and progress):
                            # A fast ranked query can finish between samples.
                            # Preserve its completed passes while the HTML loads.
                            work: dict = {"phase": "rendering" if done else "preview"}
                            if progress and progress.passes:
                                work["passes"] = progress.passes
                            yield "work " + json.dumps(work, separators=(",", ":")) + "\n"
                            last_wait = last_work = None
                        preview = needs_preview
                        if fragment := await asyncio.to_thread(
                            render,
                            "preview" if preview else "rows",
                            cursor,
                            done,
                            indexed_match,
                        ):
                            cursor = fragment["headers"].get(header_prefix + "Rows", "start")
                            page_filled = header_prefix + "Page-Filled" in fragment["headers"]
                            if trace and not fragment_at:
                                trace("first_html")
                            fragment_count, fragment_at = len(ids), time.monotonic()
                            kind = "first" if preview else "rows"
                            yield (
                                kind
                                + " "
                                + json.dumps(
                                    {"count": 1 if indexed_match is not None else count, "done": done, **fragment},
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                )
                                + "\n"
                            )
                        else:
                            yield "error Could not load search results\n"
                            return
                    elif preview_only and first_count and (fragment := await asyncio.to_thread(render, "preview", "start")):
                        yield "first " + json.dumps({"count": len(ids), **fragment}) + "\n"
                    if not stream_fragments and count_line is not None:
                        yield count_line
                # File workers already know their current batch. Opt in on this
                # stream so older clients still receive only numeric match counts.
                if batch_progress and not done and now - work_sent_at >= 0.5:
                    work = batch_progress()
                    if work[1] and work != last_work:
                        yield f"batch {work[0]} {work[1]}\n"
                        last_work, work_sent_at = work, now
                # Report phase and pass changes on the next batch. Keep
                # repeated activity in one pass on the half-second cadence.
                if progress and not done and not needs_preview:
                    wait = (progress.activity[:2], progress.passes)
                    if wait != last_wait or now - work_sent_at >= 0.5:
                        last_wait, work_sent_at = wait, now
                        key, sample = progress.sample()
                        # A finished worker restores its initial phase while
                        # the consumer is still draining the last rows.
                        if (key != last_work or now - heartbeat >= 10) and not (fragment_at and sample["phase"] == "planning"):
                            yield "work " + json.dumps(sample, separators=(",", ":")) + "\n"
                            last_work, heartbeat = key, now
                if done:
                    break
                if now - heartbeat >= 10:
                    heartbeat = now
                    yield "\n"

        # Extra rows are display-only. Their IDs must stay out of the
        # count and cached membership used by bulk actions.
        if extra_results and (extra := await asyncio.to_thread(extra_results)):
            assert render_fragment is not None
            fragment = await asyncio.to_thread(render_fragment, "rows", "start", external=extra)
            if fragment:
                yield "rows " + json.dumps({"count": last_sent, "done": True, **fragment}) + "\n"

    return _stream_response(result_ids(), header_prefix, generation, page_token)


def search_row_cursor(rows, previous):
    # Return the number of leading rows the browser can keep and a new cursor based on the ordered primary keys.

    """Pass the last cursor as `previous`, or an empty string for a new page. A changed row order can
    require replacing all the rows.
    Validate against current, permission-filtered rows. A new sort, removed
    permission or changed prefix gets an authoritative replacement page.
    A long-running disk scan can resume even after a server cache expires.
    """
    digest = hashlib.sha256()
    retained = 0
    length = 0
    head, _, signature = previous.partition(".")
    for length, row in enumerate(rows, 1):
        # Separate variable-width primary keys so [1, 23] and [12, 3] differ.
        if isinstance(row.pk, UUID):
            digest.update(row.pk.bytes)
        else:
            key = str(row.pk).encode()
            digest.update(len(key).to_bytes(4, "big") + key)
        if str(length) == head and digest.hexdigest() == signature:
            retained = length
    return retained, f"{length}.{digest.hexdigest()}"
