from django import template
from django.contrib.admin.templatetags.admin_list import admin_actions, search_form
from django.contrib.humanize.templatetags.humanize import intcomma

# Reuse Django's search parameters and action indexes without overriding
# admin templates for models which use the ordinary change list.
register = template.Library()
register.filter(intcomma)
register.inclusion_tag("django_abx_search/change_list/search_form.html")(search_form)
register.inclusion_tag("django_abx_search/change_list/actions.html", takes_context=True)(admin_actions)


@register.filter
def compact_count(value: int | str | None) -> str:
    """Shorten a record count for a narrow button. In a template, `{{ count|compact_count }}` shows `1250` as `1.3k`.
    The menu and accessible label keep the full count.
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
