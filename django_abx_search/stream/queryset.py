"""Stream the first page of a filtered or ranked Django queryset."""

from collections.abc import Callable, Iterator
from threading import Event
from typing import Any, Protocol

from django.db.models import Q, QuerySet

from django_abx_search.language.execution import ProviderSearch
from django_abx_search.pagination.paginators import iter_queryset_page, sql_predicate_cost
from django_abx_search.pagination.prefetch import iter_ranked_ids

from . import IncompleteSearch, SearchCount, SearchPreview, SearchProgress


class RankedIds(Protocol):
    """Yield primary keys in rank order up to `limit`. Stop reading when the consumer sets `stop_event`."""

    def __call__(self, *, limit: int, stop_event: Event) -> Iterator: ...


def iter_search_matches(
    stop_event: Event,
    *,
    page_size: int,
    page_query: QuerySet | None = None,
    ranked_query: QuerySet | None = None,
    requested_sort: bool = False,
    fragments: bool = False,
    search: ProviderSearch | None = None,
    result_ids: Callable[[], Iterator] | None = None,
    ranked_ids: RankedIds | None = None,
    normalize: Callable[[Any], Any] | None = None,
    progress: SearchProgress | None = None,
) -> Iterator:
    """Stream provider IDs or a SQL page with one lookahead row. An explicit sort takes precedence over ranking."""
    limit = page_size + 1
    if page_query is not None:
        if fragments and search and search.indexed_evidence:
            # The index can prove a match before we know its final position.
            # Keep the preview out of the ordered page, its cache and count.
            search.stop_event = stop_event
            quick, _ = search.indexed_bounds
            if isinstance(quick, Q) and quick != search.complete_sql_predicate and (match := next(search.indexed_witnesses(quick), None)):
                yield SearchPreview(match)
        assert page_query.model is not None
        iterator = iter_queryset_page(
            page_query.values_list("pk", flat=True),
            base_queryset=page_query.model._default_manager.using(page_query.db).values_list("pk", flat=True),
            start=0,
            size=limit,
            chunk_size=1,
        )
    elif ranked_query is not None:
        if requested_sort or (search is None and ranked_ids is None):
            # An explicit order can promote a late match. Only the ordered query
            # can certify the first row in that case.
            iterator = ranked_query.values_list("pk", flat=True)[:limit].iterator(chunk_size=1)
        elif search is not None:
            waves = (*search.sql_priorities, (search.scope, search.complete_sql_predicate))
            iterator = iter_ranked_ids(
                waves,
                search.sql_ordering,
                limit=limit,
                stop_event=stop_event,
                parallel=bool(sql_predicate_cost(search.complete_sql_predicate)[0]),
                progress=progress,
            )
        else:
            assert ranked_ids is not None
            iterator = ranked_ids(limit=limit, stop_event=stop_event)
    elif search is not None:
        search.stop_event = stop_event
        iterator = search.stream()
    elif result_ids is not None:
        iterator = result_ids()
    else:
        raise ValueError("Supply a queryset, search or result_ids")
    if progress and (page_query is not None or ranked_query is not None):
        iterator = progress.reading(iterator, "sql")
    remaining = limit
    try:
        for result_id in iterator:
            if stop_event.is_set():
                return
            pk = normalize(result_id) if normalize is not None else result_id
            if pk is not None:
                yield pk
                if ranked_query is not None:
                    remaining -= 1
                    if not remaining:
                        # A lookahead proves Next, but numeric clients require the actual total.
                        if not fragments and not stop_event.is_set():
                            yield SearchCount(ranked_query.order_by().values("pk").count())
                        return
        if search and search.partial:
            raise IncompleteSearch
    finally:
        if close := getattr(iterator, "close", None):
            close()
