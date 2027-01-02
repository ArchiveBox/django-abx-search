from collections.abc import Callable, Sequence

from django.contrib.admin.options import IncorrectLookupParameters
from django.contrib.admin.views.main import ChangeList
from django.db.models import QuerySet
from django.http import HttpRequest

from ..pagination.paginators import AcceleratedPaginator, hydrate_page, indexed_scope_page, queryset_page


def read_page_ids(
    queryset: QuerySet,
    root: QuerySet,
    offset: int,
    limit: int,
    *,
    streamed: Sequence | None = None,
    sql_search: bool = False,
    ranked_page: Callable[[int, int], Sequence | None] | None = None,
    ranked_count: int | None = None,
    pending: bool = False,
    row_count: Callable[[], int] | None = None,
) -> Sequence:
    """Read a page of matching primary keys in display order.

    Start with the records the user can see (`root`). Apply the search and ordering
    to get `queryset`. Both queries should return just primary keys. For example,
    fetch the third and fourth books by Jane Austen in title order.

    ```python
    root = books.values_list("pk", flat=True)
    matches = root.filter(author="Jane Austen").order_by("title", "pk")
    ids = read_page_ids(matches, root, offset=2, limit=2)
    ```

    Pass `streamed` to slice IDs already collected in order. A `ranked_page(offset, limit)`
    callback can return cached IDs or `None` to let the database supply the page.
    Use `sql_search=True` to prefer database ordering over cached rankings.
    """
    if streamed is not None:
        return streamed[offset : offset + limit]
    if not sql_search and ranked_page is not None:
        cached = ranked_page(offset, limit)
        if cached is not None:
            return cached
    if sql_search or ranked_count is not None:
        # Explicit ordering must consider late hits in the whole stream.
        # Avoid rebinding the entire set in every speculative index probe.
        if sql_search or (not pending and ranked_count is not None and ranked_count >= 512):
            page = indexed_scope_page(queryset, root, offset, limit)
            if page is not None:
                return page
        return list(queryset[offset : offset + limit])
    if row_count is not None:
        page = indexed_scope_page(queryset, root, offset, limit, row_count=row_count)
        if page is not None:
            return page
    return queryset_page(queryset, base_queryset=root, start=offset, size=limit)


class PagedChangeList(ChangeList):
    """Show a page of Django admin results before counting every match.

    The change list reads one extra primary key to check for a next page, then
    loads only the records on screen. With four rows per page, a fifth match
    lets the [pagination template](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/pagination.html)
    show `5+` and a Next link.

    ```python
    from django.contrib import admin
    from django_abx_search.change_list.pagination import PagedChangeList
    from django_abx_search.pagination.paginators import AcceleratedPaginator


    class BookChangeList(PagedChangeList):
        def get_results(self, request):
            self.load_page(request)
            self.display_result_count = self.observed_count
            self.result_count_cached = False
            self.set_page_links(has_next=self.has_next_page)


    class BookAdmin(admin.ModelAdmin):
        list_per_page = 4
        paginator = AcceleratedPaginator
        show_full_result_count = False

        def get_changelist(self, request, **kwargs):
            return BookChangeList
    ```

    See the [book admin](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py) and its [panel](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/admin/catalog/book/panel.html)
    for a complete example with search and ordering.
    """

    display_result_count: int
    result_count_cached: bool
    external_count = 0
    external_rows: Sequence[dict] = ()

    def load_page(
        self,
        request: HttpRequest,
        *,
        read_page: Callable[[int, int], Sequence] | None = None,
        cached_ids: Sequence | None = None,
        scope: QuerySet | None = None,
        preview: bool = False,
        pending: bool = False,
        confirmed: int | None = None,
        external: Callable[[], Sequence[dict]] | None = None,
    ) -> Sequence:
        """Fill `self.result_list` and return the IDs read, including the next ID for a full page.

        Supply `read_page(offset, limit)` for a custom source of IDs. A preview
        (`preview=True`) returns only the first record’s ID and sets `preview_has_more` if
        another is ready. Rows from `external()` follow local matches in pagination
        and stay outside the selection count and bulk actions.
        """
        start = (self.page_num - 1) * self.list_per_page
        size = self.list_max_show_all if self.show_all else self.list_per_page
        if read_page is None:
            queryset = self.queryset.values_list("pk", flat=True)
            root = self.root_queryset.values_list("pk", flat=True)

            def read_page(offset, limit):
                return queryset_page(queryset, base_queryset=root, start=offset, size=limit)

        ids = cached_ids if cached_ids is not None else read_page(0 if self.show_all else start, 2 if preview else size + 1)
        if pending and start and not ids:
            # A bookmark can be beyond the confirmed matches. Keep showing
            # the first page until the stream reaches the requested offset.
            self.page_num = 1
            start = 0
            ids = read_page(0, size + 1)
        self.preview_has_more = preview and len(ids) > 1
        if self.show_all and len(ids) > size:
            self.show_all = False
            size = self.list_per_page
            ids = read_page(start, size + 1) if start else ids[: size + 1]
        elif self.show_all:
            start = 0
            self.page_num = 1
        self.observed_count = count = start + len(ids)
        self.result_count_exact = not self.preview_has_more and len(ids) <= size
        if pending and confirmed is not None:
            count = confirmed
            self.result_count_exact = False
        if external is not None and (rows := external()):
            if not self.result_count_exact or not ids:
                count = self.queryset.order_by().values("pk").count()
                self.result_count_exact = True
            self.external_count = len(rows)
            self.external_rows = rows[max(0, start - count) : max(0, start + size - count)]
        if not ids and start and not self.external_rows:
            raise IncorrectLookupParameters
        # Only pagination includes external hits. Local bulk actions and
        # checkboxes must use the number of selectable database records.
        self.queryset.query._count_hint = count + self.external_count
        super().get_results(request)
        if self.external_count:
            self.queryset.query._count_hint = self.result_count = count
        # Recheck visibility during hydration. A concurrent edit can remove
        # a row between selecting the page and loading the related objects.
        ids = ids[:1] if preview else ids
        self.has_next_page = len(ids) > size
        self.page_start = start
        self.page_size = size
        visible = self.queryset if scope is None else scope
        self.result_list = hydrate_page(visible, ids[:size], candidate_row=scope is not None)
        return ids

    def set_page_links(self, *, has_next: bool, numbered: bool = True) -> None:
        """Build Previous and Next links that keep the current search, filters and sort order.

        Set `display_result_count` and `result_count_cached` first. Numbered links appear
        when the total is exact or cached. Use `numbered=False` to skip them.
        """
        total = self.display_result_count + self.external_count
        has_next = has_next or (bool(self.external_count) and self.page_num * self.list_per_page < total)
        self.next_page_url = self.get_query_string({"p": self.page_num + 1}, remove=["all"]) if has_next else None
        self.previous_page_url = self.get_query_string({"p": self.page_num - 1}, remove=["all"]) if self.page_num > 1 else None
        if not numbered or not (self.result_count_exact or self.result_count_cached):
            return
        display_paginator = AcceleratedPaginator(range(total), self.list_per_page)
        self.display_num_pages = display_paginator.num_pages
        self.display_page_links = display_paginator.page_links(
            self.page_num,
            lambda number: self.get_query_string({"p": number}, remove=["all"]),
        )
