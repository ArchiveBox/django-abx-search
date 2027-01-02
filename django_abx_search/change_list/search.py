"""Search an admin's permitted fields using the same lookups shown in autocomplete."""

from django.contrib.admin.utils import lookup_spawns_duplicates
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db import models
from django.db.models import Q

from django_abx_search.language import parse
from django_abx_search.language.search import SQLSearch

TEXT = {
    "icontains": "contains ignoring case",
    "istartswith": "starts with ignoring case",
    "iendswith": "ends with ignoring case",
    "iexact": "equals ignoring case",
    "contains": "contains",
    "startswith": "starts with",
    "endswith": "ends with",
}
ORDER = {"gt": "greater than", "gte": "at least", "lt": "less than", "lte": "at most"}


class SearchAdminMixin:
    """Add field comparisons to an existing ModelAdmin with `search_fields`.

    For `search_fields = ("title", "author__name")`, type `title__` to choose a
    comparison or search for `title:django ~author__name__iexact:anonymous`.
    Ordinary text still uses the admin's own search. A backend can implement
    `search_model(queryset, term)` and return a Q condition for an individual
    term, or return None to use the Django lookup. The queryset carries the
    model and the current user's scope.
    """

    search_operator_fields = None

    def get_search_backend(self, request) -> object | None:
        """Return a provider supporting search_model(queryset, term), or use Django alone."""
        return

    def get_search_operators(self, request):
        # Use only paths already exposed by this admin. Never walk arbitrary
        # relationships, JSON keys, or lookups supplied by the browser.
        fields = {}
        paths = self.get_search_fields(request) if self.search_operator_fields is None else self.search_operator_fields
        for path in paths:
            path = path.lstrip("^=@")
            model = self.model
            try:
                for part in path.split("__"):
                    field = model._meta.get_field(part)
                    model = field.related_model
            except (AttributeError, FieldDoesNotExist):
                continue
            if field.is_relation or not field.concrete:
                continue
            ops = {"exact": "equals", "isnull": "is null"}
            if isinstance(field, (models.CharField, models.TextField)):
                ops.update(TEXT)
            elif isinstance(field, (models.IntegerField, models.DecimalField, models.FloatField, models.DateField)):
                ops.update(ORDER)
            elif not isinstance(field, (models.UUIDField, models.BooleanField)):
                continue
            fields[path] = {op: label for op, label in ops.items() if field.get_lookup(op)}
        return fields

    def get_search_results(self, request, queryset, search_term):
        if (
            not search_term
            or not any(mark in search_term for mark in (":", "__", " OR ", "~"))
            or search_term.startswith(("http://", "https://"))
        ):
            return super().get_search_results(request, queryset, search_term)
        fields = self.get_search_operators(request)
        search = getattr(self.get_search_backend(request), "search_model", None)
        plain = super().get_search_results
        duplicates = False

        def predicate(term):
            nonlocal duplicates
            if term.field in ("word", "literal"):
                # Reuse custom free-text search without dropping any filters
                # already applied to this queryset by the admin.
                matches, _ = plain(request, queryset, f'"{term.value}"')
                return Q(pk__in=matches.order_by().values("pk"))
            if term.field in fields:
                path = term.field
                op = term.comparison("icontains", insensitive=True) if "icontains" in fields[path] else "exact"
            else:
                path, _, op = term.field.rpartition("__")
            if op not in fields.get(path, {}):
                raise ValueError("Unknown search field or comparison")
            duplicates |= lookup_spawns_duplicates(self.opts, path)
            if search:
                condition = search(queryset, term)
                if condition is not None:
                    return condition
            value = term.value
            if op == "isnull":
                if value.lower() not in ("true", "false"):
                    raise ValueError("Expected true or false")
                value = value.lower() == "true"
            return Q(**{f"{path}__{op}": value})

        try:
            tree = parse(search_term, operators=fields)
            matches = SQLSearch(queryset, tree, predicate).sql_queryset()
        except (ValidationError, ValueError, OverflowError):
            # A malformed filter must never turn into an unfiltered bulk action.
            return queryset.none(), False
        return matches, duplicates
