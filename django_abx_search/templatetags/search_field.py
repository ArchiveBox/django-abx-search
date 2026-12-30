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
    # Render a search box with editable filters using the `{% search_field %}` template tag.

    # Django supplies `context`. Each entry in `operators` names a field with `key` and can suggest values
    # with `choices`. For live suggestions, pass a URL in `suggestions`. The form submits plain text under
    # `name`.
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
