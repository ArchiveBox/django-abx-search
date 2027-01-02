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
    """Add editable filters and autocomplete to a Django search form. In `author:"Jane Austen"`,
    `author` is the operator and `Jane Austen` is the value. The form submits the whole query
    as plain text in `q`, so a filtered page can be bookmarked or shared.

    Pass the current query and the available operators from the view to the template.

    ```python
    context = {
        "query": request.GET.get("q", ""),
        "operators": [
            {"key": "title", "description": "Book title", "icon": "folder"},
            {"key": "author", "description": "Author", "icon": "user", "aliases": ["by"]},
            {"key": "language", "description": "Language", "icon": "globe", "choices": ["en", "fr"]},
        ],
    }
    ```

    ```django
    {% load search_field %}
    <form role="search" method="get">
      {% search_field query operators=operators label="Search books" %}
      <button type="submit">Search</button>
    </form>
    ```

    - **Filtering** · The view decides how to match results. Pass the same field names and
      `aliases={"by": "author"}` to `parse()` so `by:"Jane Austen"` works like `author:"Jane Austen"`.
    - **Suggestions** · Use `choices` for a fixed list. For live results, pass a URL as `suggestions`.
      Typing `title:Adve` sends `operator=title&prefix=Adve`. Return a JSON object such as
      `{"values": ["The Adventures of Tom Sawyer"]}` using only records the current user can see.
    - **Values** · Pass `list_fields` to suggest each value in `language:en,fr`. Include fields in
      `free_suggestions` to offer the text as typed, or in `literal_fields` to quote the chosen value.
    - **Comparisons** · Use `lookups` and `examples` to suggest searches such as `title__icontains:world`.
    - **Multiple forms** · Give each field a distinct `field_id` and accessible `label`. Set `name` to
      change the query parameter and `scope_label` to show which collection the search covers.

    [View and suggestion endpoint](tests/urls.py) · [Search template](tests/templates/books.html)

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
