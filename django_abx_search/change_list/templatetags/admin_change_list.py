from django import template
from django.contrib.admin.templatetags.admin_list import admin_actions, search_form
from django.contrib.humanize.templatetags.humanize import intcomma
from django.utils.translation import gettext

from django_abx_search.templatetags.search_field import search_field

# Reuse Django's search parameters and action indexes without overriding
# admin templates for models which use the ordinary change list.
register = template.Library()
register.filter(intcomma)
register.inclusion_tag("django_abx_search/change_list/actions.html", takes_context=True)(admin_actions)


@register.inclusion_tag("django_abx_search/field.html", takes_context=True)
def admin_search_field(context, cl):
    """Render the operator editor with the fields this admin allows for the current request."""
    get_fields = getattr(cl.model_admin, "get_search_operators", None)
    fields = get_fields(context.request) if get_fields else {}
    label = gettext("Search %(model)s") % {"model": cl.opts.verbose_name_plural}
    return search_field(
        context,
        cl.query,
        placeholder=getattr(cl, "search_placeholder", "") or label,
        label=label,
        operators=[{"key": name, "icon": "database", "description": name.replace("__", " › ").replace("_", " ")} for name in fields],
        lookups={"fields": [([name], ops) for name, ops in fields.items()]},
    )


@register.simple_tag(takes_context=True, name="search_form")
def render_search_form(context, cl, template_name="django_abx_search/change_list/search_form.html"):
    """Render the search toolbar for the current Django admin change list (`cl`).

    The default panel calls this tag. In a custom panel, load it after `admin_list`
    so the toolbar includes the Filters button and the model’s Add link when available.

    ```django
    {% load search_form from admin_change_list %}
    {% search_form cl %}
    ```

    Pass a second argument to use a template that extends `django_abx_search/change_list/search_form.html`.
    The tag keeps the current user’s permissions and popup settings available to the template.
    """
    # Django's search inclusion tag drops add permissions and popup parameters.
    # Render its fields in the current context so change_list_object_tools can
    # still select the per-model template and preserve filters on the Add link.
    with context.push(**search_form(cl)):
        return context.template.engine.get_template(template_name).render(context)


@register.filter
def compact_count(value: int | str | None) -> str:
    """Shorten a record count for a narrow button.

    `{{ count|compact_count }}` displays `1250` as `1.3k`. Keep the full count in the
    button’s accessible label so screen readers announce the exact number.
    """
    count = int(value or 0)
    if count < 1000:
        return str(count)
    if count < 10000:
        return f"{((count + 99) // 100) / 10:g}k"
    if count < 999500:
        return f"{(count + 500) // 1000}k"
    return f"{((count + 50000) // 100000) / 10:g}M"


@register.filter
def action_buttons(choices, form):
    """Turn the actions Django allows for this request into buttons and menus.

    In a custom action template, loop over `action_choices|action_buttons:action_form`.
    Each entry contains a name, a label and either a list of menu choices or `None`
    for a single button. Use `action_groups` and `action_labels` on the
    [action form](#action_buttonshtml) to group actions such as “Require login” and
    “Allow public access” under “Access”.
    """
    # Django has already checked permissions and ordered the choices for this request.
    # Group only those choices, keeping each menu at its first available action.
    groups = {action: group for group, names in getattr(form, "action_groups", {}).items() for action in names}
    labels = getattr(form, "action_labels", {})
    buttons = []
    menus = {}
    for value, label in choices:
        if not value:
            continue
        label = labels.get(value, label)
        if group := groups.get(value):
            if group not in menus:
                menus[group] = []
                buttons.append((group, labels.get(group, group), menus[group]))
            menus[group].append((value, label))
        else:
            buttons.append((value, label, None))
    return buttons
