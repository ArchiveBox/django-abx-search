import json

from django import template

register = template.Library()


@register.inclusion_tag("django_abx_search/field.html", takes_context=True)
def search_field(
    context,
    value="",
    name="q",
    field_id="searchbar",
    placeholder="Search…",
    *,
    label="Search",
    scope_label="",
    scope_title="",
    scope_icon="folder",
    operators=(),
    suggestions="",
    list_fields=(),
    literal_fields=(),
    free_suggestions=(),
    lookups=None,
    examples=(),
):
    """Render a search box with editable filters using the `{% search_field %}` template tag.

    - **[Search field](django_abx_search/templatetags/search_field.py)** · `name` sets the query parameter (default `q`). `scope_label` displays the current folder or collection next to the editable text.
    - **Suggestions** · Add `choices` to a field for a fixed list. For live suggestions, set `suggestions` to a
      view URL. The browser sends `operator` and `prefix`. Return JSON with a `values` list the current user can
      see.
    - **Aliases** · Add `"aliases": ["by"]` to the author field and pass `aliases={"by": "author"}` to `parse`.
    - `list_fields` offers suggestions for each value in a list such as `language:en,fr`.
    - `lookups` and `examples` help users discover Django comparisons such as `title__icontains:world`. [View and suggestion endpoint](tests/urls.py) · [Search template](tests/templates/books.html)

    ![Autocomplete offers three matching titles as the reader types title:Adve on a phone](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/input/titles.png)
    """
    # The caller knows which fields and values are visible to this user.
    # Keep that same scope when rendering inline choices and fetching completions.
    return {
        "placeholder": placeholder,
        "label": label,
        "scope_label": scope_label,
        "scope_title": scope_title,
        "scope_icon": scope_icon,
        "value": value or "",
        "name": name,
        "field_id": field_id,
        "operators": json.dumps(operators),
        "suggestions": suggestions,
        "list_fields": json.dumps(list_fields),
        "literal_fields": json.dumps(literal_fields),
        "free_suggestions": json.dumps(free_suggestions),
        # Large catalogs can be cached as JSON between requests.
        "lookups": lookups if isinstance(lookups, str) else json.dumps(lookups or {}),
        "examples": json.dumps(examples),
        "assets_in_head": context.get("search_field_assets_in_head"),
    }
