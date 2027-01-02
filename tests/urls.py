import shlex
from typing import ClassVar

from catalog.models import Book
from django.contrib import admin
from django.contrib.admin.helpers import ActionForm
from django.contrib.flatpages.admin import FlatPageAdmin
from django.contrib.flatpages.models import FlatPage
from django.db.models import Q
from django.http import HttpResponseBadRequest, JsonResponse
from django.shortcuts import render
from django.urls import path
from django.views.generic import ListView

from django_abx_search.change_list.pagination import PagedChangeList
from django_abx_search.change_list.results import search_rows_response
from django_abx_search.change_list.search import SearchAdminMixin
from django_abx_search.pagination.paginators import AcceleratedPaginator
from django_abx_search.pagination.search import QuerySetSearch
from django_abx_search.stream import search_row_cursor

admin.site.unregister(FlatPage)


class PageActions(ActionForm):
    mobile_action_icons = True
    action_groups: ClassVar = {"permissions": ("require_login", "allow_public_access")}
    action_labels: ClassVar = {"permissions": "Access"}


@admin.register(FlatPage)
class PageAdmin(SearchAdminMixin, FlatPageAdmin):
    change_list_template = "django_abx_search/change_list/change_list.html"
    list_display = ("title", "url")
    search_fields = ("title", "url")
    list_filter = ("sites",)
    list_per_page = 8
    ordering = ("title",)
    action_form = PageActions
    actions = ("require_login", "allow_public_access")

    @admin.action(description="Require login")
    def require_login(self, request, queryset):
        queryset.update(registration_required=True)

    @admin.action(description="Allow public access")
    def allow_public_access(self, request, queryset):
        queryset.update(registration_required=False)


class BookChangeList(PagedChangeList):
    def get_results(self, request):
        self.load_page(request, preview=request.headers.get("X-Search-Fragment") == "preview")
        if previous := request.headers.get("X-Search-Rows"):
            self.retained_rows, self.row_cursor = search_row_cursor(self.result_list, previous)
        self.display_result_count = self.observed_count
        self.result_count_cached = False
        self.set_page_links(has_next=self.has_next_page)


@admin.register(Book)
class BookAdmin(SearchAdminMixin, admin.ModelAdmin):
    list_display = ("book_title", "byline")
    list_display_links = ("book_title",)
    search_fields = ("title", "author")
    actions_on_top = False
    actions_on_bottom = True
    list_per_page = 4
    list_max_show_all = 10
    ordering = ("title",)
    paginator = AcceleratedPaginator
    show_full_result_count = False
    change_list_template = "admin/catalog/book/change_list.html"

    def get_changelist(self, request, **kwargs):
        return BookChangeList

    def changelist_view(self, request, extra_context=None):
        response = super().changelist_view(request, extra_context)
        return search_rows_response(request, response, template_name="admin/catalog/book/rows.html", infinite_scroll=True)

    @admin.display(description="Title", ordering="title")
    def book_title(self, obj):
        return obj.title

    @admin.display(description="Author", ordering="author")
    def byline(self, obj):
        return obj.author


admin.site.enable_nav_sidebar = False


FIELDS = {"title": "title", "author": "author", "language": "language", "number": "pk"}


def books(request):
    query = request.GET.get("q", "")
    records = Book.objects.all()
    # The editor submits plain text. This view supports just the listed fields.
    try:
        terms = shlex.split(query)
    except ValueError as exc:
        return HttpResponseBadRequest(str(exc))
    for term in terms:
        key, _, value = term.partition(":")
        if key == "by":
            key = "author"
        if key in {"title__icontains", "title__istartswith", "author__icontains", "author__istartswith"}:
            records = records.filter(**{key: value})
        elif key in FIELDS:
            records = records.filter(**{FIELDS[key] + "__in": value.split(",")})
    return render(
        request,
        "books.html",
        {
            "query": query,
            "books": records.order_by("title"),
            "operators": [
                {"key": "title", "icon": "folder", "description": "Book title"},
                {"key": "author", "icon": "user", "description": "Author", "aliases": ["by"]},
                {"key": "language", "icon": "globe", "description": "Language code", "choices": ["en", "fr"]},
                {"key": "number", "icon": "database", "description": "Gutenberg number"},
            ],
            "list_fields": ["language"],
            "examples": ["title__icontains:world", "author__istartswith:Jane"],
            "lookups": {"fields": [[["title", "author"], {"icontains": "contains", "istartswith": "starts with"}]]},
        },
    )


def suggestions(request):
    field = FIELDS.get(request.GET.get("operator"))
    if field is None:
        return HttpResponseBadRequest("Unknown operator")
    choices = Book.objects.filter(**{field + "__icontains": request.GET.get("prefix", "")})
    return JsonResponse({"values": [str(value) for value in choices.order_by(field).values_list(field, flat=True).distinct()[:8]]})


class BookList(ListView):
    queryset = Book.objects.order_by("title", "pk")
    paginator_class = AcceleratedPaginator
    paginate_by = 2
    template_name = "pagination.html"

    def get_queryset(self):
        books = super().get_queryset()
        self.query = self.request.GET.get("q", "").strip()
        if self.query:
            predicate = Q(title__icontains=self.query) | Q(author__icontains=self.query)
            books = books.filter(pk__in=QuerySetSearch(books).stream_sql(predicate))
        return books

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page = context["page_obj"]

        def page_url(number):
            params = self.request.GET.copy()
            params["page"] = number
            return "?" + params.urlencode()

        context["page_links"] = page.paginator.page_links(page.number, page_url)
        if page.has_previous():
            context["previous_page_url"] = page_url(page.previous_page_number())
        if page.has_next():
            context["next_page_url"] = page_url(page.next_page_number())
        return context


urlpatterns = [
    path("admin/", admin.site.urls),
    path("", books),
    path("suggestions/", suggestions, name="suggestions"),
    path("pages/", BookList.as_view()),
]
