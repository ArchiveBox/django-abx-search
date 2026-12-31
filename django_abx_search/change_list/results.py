from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from copy import copy
from typing import Generic, TypeVar, cast

from django.contrib.admin import ModelAdmin
from django.contrib.admin.templatetags.admin_list import ResultList, result_list, results
from django.contrib.admin.utils import display_for_value
from django.contrib.admin.views.main import ChangeList
from django.db.models import Model
from django.http import HttpRequest, HttpResponse
from django.template.response import TemplateResponse
from django.utils.html import format_html

T = TypeVar("T", bound=Model)


class ResultRows(Generic[T]):
    """Render a table whose columns are ModelAdmin display methods, including batches rendered later."""

    def __init__(
        self,
        admin: ModelAdmin,
        names: Sequence[str],
        *,
        links: Container[str] | None,
        url_for_result: Callable[[T], str],
        preserved_filters: str = "",
        classes: Mapping[str, str] | None = None,
    ):
        # Django's generic lookup_field probes model metadata and raises
        # FieldDoesNotExist for each method cell. Bind once for all batches.
        self.names = names
        self.url_for_result = url_for_result
        self.preserved_filters = preserved_filters
        self.columns = []
        for name in names:
            method = getattr(admin, name)
            empty_value = getattr(method, "empty_value_display", admin.get_empty_value_display())
            css = "action-checkbox" if name == "action_checkbox" else f"field-{name}"
            if classes and name in classes:
                css += " " + classes[name]
            self.columns.append((method, empty_value, css, name in (links or ())))

    def headers(self) -> list[dict]:
        """Use the method descriptions for a read-only list without admin sorting links."""
        return [
            {"text": column[0].short_description, "class_attrib": format_html(' class="column-{}"', name)}
            for name, column in zip(self.names, self.columns, strict=True)
        ]

    def render(self, objects: Iterable[T]) -> list[ResultList]:
        rows = []
        for obj in objects:
            row = ResultList(None)
            for method, empty_value, css, link in self.columns:
                value = display_for_value(method(obj), empty_value)
                if link:
                    url = self.url_for_result(obj)
                    if self.preserved_filters:
                        url += "?" + self.preserved_filters
                    row.append(format_html('<th class="{}"><a href="{}">{}</a></th>', css, url, value))
                else:
                    row.append(format_html('<td class="{}">{}</td>', css, value))
            rows.append(row)
        return rows


def result_context(cl: ChangeList, cached_rows: list | None, cached_filters: str | None) -> dict:
    # Always rebuild sort links. The rows may come from an earlier request,
    # but Django's return URLs must preserve the current filters.
    empty = copy(cl)
    empty.result_list = []
    data = {**result_list(empty), "cl": cl}
    if cached_rows is not None and cached_filters != cl.preserved_filters and cl.list_display_links:
        links = copy(cl)
        links.list_display = cl.list_display_links
        columns = [cl.list_display.index(name) for name in links.list_display]
        for row, link in zip(cached_rows, results(links), strict=True):
            for index, cell in zip(columns, link, strict=True):
                row[index] = cell
    return data


def search_rows_response(
    request: HttpRequest,
    response: HttpResponse,
    *,
    template_name: str,
    header_prefix: str = "X-Search-",
    infinite_scroll: bool = False,
) -> HttpResponse:
    """Send only the rows added since the browser's last search cursor."""
    from django.utils.cache import patch_vary_headers

    patch_vary_headers(response, tuple(header_prefix + name for name in ("Rows", "Generation", "Page", "Fragment")))
    context = getattr(response, "context_data", None) or {}
    cl = context.get("cl")
    if cl is None:
        return response
    # Only the change list template response supplies a cl in its context.
    response = cast(TemplateResponse, response)
    cursor = header_prefix + "Rows"
    if (
        infinite_scroll
        and cl.page_num > 1
        and request.headers.get(cursor) == "0"
        and request.headers.get(header_prefix + "Fragment") == "rows"
    ):
        # Leave the form and filters in place while appending another page.
        context["additions"] = cl
        response.template_name = template_name
        response[cursor] = cl.row_cursor
        return response
    if getattr(cl, "preview_has_more", False):
        response[header_prefix + "More-Rows"] = "1"
    if hasattr(cl, "row_cursor"):
        # Explicit sorting can put a late match above an existing row, even
        # after the page fills. Only rank order can stop at a full page.
        if (
            cl.next_page_url
            and not cl.preview_has_more
            and not cl.show_all
            and "o" not in request.GET
            and str(cl.page_num) == request.GET.get("p", "1")
        ):
            response[header_prefix + "Page-Filled"] = "1"
        response[cursor] = cl.row_cursor
        if cl.retained_rows:
            # Actions and pagination use the full page. Give only the new
            # suffix to the row template, without mutating the change list.
            additions = copy(cl)
            additions.result_list = cl.result_list[cl.retained_rows :]
            context["additions"] = additions
            response.template_name = template_name
            response[header_prefix + "Retained"] = str(cl.retained_rows)
    return response
