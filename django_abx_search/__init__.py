"""### `search_field`

Use `{% load search_field %}` and `{% search_field query operators=operators %}` in a search form.
The [template tag](django_abx_search/templatetags/search_field.py) fills
[field.html](django_abx_search/templates/django_abx_search/field.html) with
the initial query and each operator’s `key` and optional `choices`. Editing a badge updates the
plain text submitted under `name` (default `q`). The `scope_label` stays visible beside the query.

For live suggestions, set `suggestions` to your view’s URL. The [browser](django_abx_search/static/django_abx_search/field.js)
sends GET parameters `operator` and `prefix`. Return a JSON object with a `values` list restricted
to choices the current user may see.

### `field:value`

The [parser](django_abx_search/language/__init__.py) accepts a field name followed by a word or
quoted phrase. In `author:"Jane Austen" (title:Pride OR title:Emma) ~status:draft`, spaces mean
`AND`, parentheses group alternatives and `~` excludes drafts. Supply `author`, `title` and
`status` in `operators` when parsing this query.

### `search_content_ids`

To add a [search provider](tests/providers.py), register an instance by its lowercase `name`.
Set `enabled_key` to the configuration key that turns the provider on and `config.search_scan`
to indicate whether it scans every record.

When selected, the provider receives `search_content_ids(query, *, environ, timeout, stop_event)`.
Return an iterator of primary keys with a `close()` method. Check the timeout in seconds and stop
reading when the supplied cancellation event is set.

### `django_abx_search/pagination.html`

Include the [navigation template](django_abx_search/templates/django_abx_search/pagination.html)
after a list. Pass `page_obj` and the links returned by `AcceleratedPaginator.page_links()` as
`page_links`. Your view supplies `previous_page_url` and `next_page_url` when those pages exist.

Extend the template to replace the `controls` or `summary` blocks. The `classes` and `attributes`
blocks customize the navigation element.

### `readSearchStream`

`readSearchStream(response, progress, renderResults, updateCount)`

Load [the browser script](django_abx_search/static/django_abx_search/search_stream.js) and create
`searchProgress(pageSize)` for each search. Pass the response from `fetch()` to `readSearchStream`.
It updates the count as results arrive and waits for your `renderResults(fragment, count, done)`
callback to finish before passing it the next group of rows.

### `syncSearchRows`

`syncSearchRows(current, incoming, retained=0, idKey='resultId')`

In the callback, pass the current results container and the new rows from `searchFragment(await fragment.text())`.
The browser matches rows by `data-result-id` so a checked row stays selected as its position changes.
[See the complete form and callback](tests/templates/stream.html).

### `changelistSearch`

`changelistSearch(options)`

Call once when the search form and results are on the page. Supply `fetchSearch` to request results
from your view and `pageSize` for progress reporting. The returned function runs a search for a form.

A new search replaces the query in the address bar and cancels the previous request. As results arrive,
the browser updates rows, counts and pagination. Set `readOnly: true` for a list without admin actions
or `infiniteScroll: true` to load subsequent pages on scroll.

### `change_list_template`

Register `django_abx_search.change_list` in `INSTALLED_APPS` to enable these templates. Set this attribute on a `ModelAdmin` to [`django_abx_search/change_list/change_list.html`](django_abx_search/change_list/templates/django_abx_search/change_list/change_list.html).

Django builds the table from the current queryset, search term, filters and ordering on each request.
The browser remembers whether the filter panel is collapsed. Selecting rows changes which records
Django sends to the chosen action.

Extend the template to add controls in `changelist_tools` or replace `change_list_panel`.

### `change_list_panel.html`

Use the [panel](django_abx_search/change_list/templates/django_abx_search/change_list/change_list_panel.html)
with Django’s current change list in `cl`. Override `before_form` or `after_form` to put content
outside the action form. Override `result_list` to change how matching records appear or `filters`
to replace the filter panel.

### `search_form.html`

The [search toolbar](django_abx_search/change_list/templates/django_abx_search/change_list/search_form.html)
displays `cl.query` and the current result count. Use `toolbar_tools` for extra controls,
`search_input` for a custom input or `search_count` to change the count display.

### `filters.html`

The [filter panel](django_abx_search/change_list/templates/django_abx_search/change_list/filters.html)
renders the filters Django builds for this request. Choosing a filter changes the query string.
The browser stores the panel’s open or closed state separately.

### `actions.html`

The [action toolbar](django_abx_search/change_list/templates/django_abx_search/change_list/actions.html)
uses the actions Django makes available to the current user. Override `action_buttons` to change
the controls or `action_summary` to replace the selection count.

### `action_buttons.html`

Group related actions into a dropdown on your admin’s action form. Django checks the current user’s
permissions on every request. Each menu appears in place of its first available action. Choosing an
option submits the checked rows or all matching records if the user selected across pages.
Explicit groups keep their menus even with ten or more actions.

```python
from django.contrib.admin.helpers import ActionForm


class PageActions(ActionForm):
    action_groups = {"permissions": ("require_login", "allow_public_access")}
    action_labels = {"permissions": "Access"}
    mobile_action_icons = True
```

- **ModelAdmin** · Set `action_form = PageActions` and register the two actions in `actions`.
- **Labels** · `action_labels` can rename menu headings and individual actions.
- **Mobile** · `mobile_action_icons` shows just the icons on small screens. Labels stay visible by default.
- **Custom buttons** · Extend [action_buttons.html](django_abx_search/change_list/templates/django_abx_search/change_list/action_buttons.html)
  and override `action_button`. Use `value` for the action name, `label` for its caption and
  `{{ block.super }}` for the standard control.

### `action_summary.html`

The [summary](django_abx_search/change_list/templates/django_abx_search/change_list/action_summary.html)
reads the number of matches from `cl`. As users check rows, the browser updates the selected count.

### `selection_menu.html`

The [selection menu](django_abx_search/change_list/templates/django_abx_search/change_list/selection_menu.html)
switches between the current page and every record matching the filters. Django reads the
`select_across` field when the user submits an action.
"""
