"""### `search_field`

- **[Search field](django_abx_search/templatetags/search_field.py)** · `name` sets the query parameter (default `q`). `scope_label` displays the current folder or collection next to the editable text.
- **Suggestions** · Add `choices` to a field for a fixed list. For live suggestions, set `suggestions` to a
  view URL. The browser sends `operator` and `prefix`. Return JSON with a `values` list the current user can
  see.
- **Aliases** · Add `"aliases": ["by"]` to the author field and pass `aliases={"by": "author"}` to `parse`.
- `list_fields` offers suggestions for each value in a list such as `language:en,fr`.
- `lookups` and `examples` help users discover Django comparisons such as `title__icontains:world`. [View and suggestion endpoint](tests/urls.py) · [Search template](tests/templates/books.html)

![Autocomplete offers three matching titles as the reader types title:Adve on a phone](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/input/titles.png)

### `field:value`

The parser returns a single condition or a group of conditions. Spaces mean `AND`. Parentheses group
alternatives, and `~` excludes a term or group.

- `operators` names searchable fields. Check Django lookup paths like `title__exact` against the allowed
  fields before filtering.
- `substring(field, term)` matches punctuation literally and honors `^` and `$` at unquoted edges. Uppercase
  letters trigger case-sensitive matching for ordinary text.
- `external_query(query, {"library": "branch"})` separates the provider, selected sources and search text.
  For `branch:central author:Austen`, the library provider gets the source `central` and query
  `author:Austen`.

### `search_content_ids`

- Register [search providers](tests/providers.py) by name. Each declares an `enabled_key` and whether it scans records with `config.search_scan`.
- [`get_backend(backends, config)`](django_abx_search/backends/__init__.py) prefers the enabled `SEARCH_BACKEND_ENGINE`, then tries registration order. Full scans become eligible when all indexes are disabled and any configured provider is registered.
- Implement `search_content_ids(query, *, environ, timeout, stop_event)` to yield matching IDs, or
  `search_word_pages` for single-word searches in batches.

### `django_abx_search/pagination.html`

- **Numbered pages** · Pass an ordered queryset and page size to [`AcceleratedPaginator`](django_abx_search/pagination/paginators.py). The [list view](tests/urls.py) builds page URLs that keep the search text.
- **Next and Previous** · `queryset_page` can fetch one extra row to check for another page.
  `queryset_page_count` puts a time limit on an optional total.
- **Batch work** · [`PagedQuerySet.paged_iterator()`](django_abx_search/pagination/models.py) finishes each database read before yielding a batch for processing.

The [page template](django_abx_search/templates/django_abx_search/pagination.html) shows fewer links on phones. Override `controls` or `summary` to change the navigation or page count.

![Page five of ten with Previous, Next and compact page links](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/pagination/compact.png)

### `readSearchStream`

Load [the browser script](django_abx_search/static/django_abx_search/search_stream.js) in the [results page](tests/templates/stream.html). Pass the response from `fetch()` to `readSearchStream`. Match HTML rows by `data-result-id` to keep their checkboxes selected as they move.

```js
const progress = searchProgress(20);
await readSearchStream(response, progress, async fragment => {
    syncSearchRows(rows, searchFragment(await fragment.text()));
});
```

### `syncSearchRows`

`syncSearchRows(current, incoming, retained=0, idKey='resultId')`

In the callback, pass the current results container and the new rows from `searchFragment(await fragment.text())`.
The browser matches rows by `data-result-id` so a checked row stays selected as its position changes.
[See the complete form and callback](tests/templates/stream.html).

### `changelistSearch`

`changelistSearch(options)`

Call once when the search form and results are on the page. Supply `fetchSearch` to request results
from the Django view and `pageSize` for progress reporting. The returned function runs a search for a form.

A new search replaces the query in the address bar and cancels the previous request. As results arrive,
the browser updates rows, counts and pagination. Set `readOnly: true` for a list without admin actions
or `infiniteScroll: true` to load subsequent pages on scroll.

### `change_list_template`

The [admin list](django_abx_search/change_list/templates/django_abx_search/change_list/change_list.html) uses Django’s current search, filters, ordering and allowed actions. It remembers when a user collapses the filter panel.

| Customize | Template blocks |
|---|---|
| [Search toolbar](django_abx_search/change_list/templates/django_abx_search/change_list/search_form.html) | `toolbar_tools`, `search_input`, `search_count` |
| [List and filters](django_abx_search/change_list/templates/django_abx_search/change_list/change_list_panel.html) | `before_form`, `after_form`, `result_list`, `filters` |
| [Actions and selection count](django_abx_search/change_list/templates/django_abx_search/change_list/actions.html) | `action_buttons`, `action_summary` |

![Four results match both the search for form and the selected site](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/filters.png)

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

Group related actions into a dropdown on the admin action form. Django checks the current user’s
permissions on every request. Each menu appears in place of its first available action. Choosing an
option submits the checked rows or all matching records if the user selected across pages.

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

![All 24 flat pages selected across three pages of results](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/select_across.png)
"""
