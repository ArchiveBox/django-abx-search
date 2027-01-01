# django-abx-search

[![Tests](https://github.com/ArchiveBox/django-abx-search/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-abx-search/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-306998?logo=python&logoColor=white)

🔎 **Search and filter Django records, review live results and apply changes across pages.**

![A book search with author and language filters](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/input/results.png)

| Task | Search options |
|---|---|
| Discover available filters | [Suggestions and editable filter badges](#search_field) |
| Search for an exact phrase or exclude a group of results | [Words, quotes, alternatives and exclusions](#fieldvalue) |
| Find words in a document as well as its title | [Full-text search](#search_content_ids) with [results limited to accessible records](#filter_search_ids) |
| Browse a large collection | [Numbered pages](#django_abx_searchpaginationhtml) or [infinite scrolling](#changelistsearch) |
| Review matches as they arrive | [Live results and counts](#search_stream_response) with [selections preserved](#readsearchstream) |
| Update many records at once | [Django admin filters](#change_list_template) and [actions for selected rows or all matches](#action_buttonshtml) |

```mermaid
flowchart LR
    A[Search terms and filters] --> B[Database records]
    A --> C[Full text of documents]
    B --> D[Matching records the reader can access]
    C --> D
    D --> E[Numbered pages]
    D --> F[Live results]
```

1. **Install**

   ```sh
   uv add django-abx-search
   ```

2. **Form and page templates** · `settings.py`

   ```python
   INSTALLED_APPS += ["django_abx_search"]
   ```

   ```python
   # views.py
   operators = [
       {"key": "title", "description": "Book title", "icon": "folder"},
       {"key": "author", "description": "Author", "icon": "user"},
       {"key": "language", "description": "Language", "icon": "globe", "choices": ["en", "fr"]},
   ]
   ```

   ```django
   {% load search_field %}
   <form method="get">
     {% search_field query operators=operators %}
     <button>Search</button>
   </form>
   ```

   - Pass `operators` and `query=request.GET.get("q", "")` in the template context.
   - Use ↑ and ↓ to select a suggestion, Tab to complete it and Esc to close the menu.

   ![Keyboard suggestions for title, author and language](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/input/suggestions.png)

3. **Database search** · `views.py`

   ```python
   from django_abx_search.language import parse, substring
   from django_abx_search.language.search import SQLSearch


   def search_books(books, query):
       if not query.strip():
           return books
       fields = {"author", "title", "language"}
       tree = parse(query, operators=fields)

       def condition(term):
           if term.field in {"word", "literal"}:
               return substring("title", term)
           if term.field not in fields:
               raise ValueError("Choose a title, author or language filter")
           return substring(term.field, term)

       return SQLSearch(books, tree, condition).sql_queryset()
   ```

   - **Access** · Start with records the reader can see. Show invalid queries as form errors.
   - **Combine filters** · `author:"Arthur Conan Doyle" (title:Adventures OR title:World)` searches two possible titles by one author.
   - **Exclude records** · `author:"Jane Austen" ~title:pride` keeps the other novels.
   - **Match the beginning or end** · `title:^"The Adventures"` matches a prefix. `title:World$` matches a suffix. `title:^"The Lost World"$` matches a whole title.

   ![Excluding Pride and Prejudice from Jane Austen’s books leaves Emma, Persuasion and Sense and Sensibility](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/language/exclude.png)

   [Stream results into a page](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/test_stream.py) · [Keep selections while searching](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/stream.html) · [Page through matches](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py)

   Checked rows stay selected as the search changes.

   ![A checked book remains visible as a second search begins](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/stream/waiting.png)

   ![Four books by Arthur Conan Doyle after the search finishes, with Sherlock Holmes still checked](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/stream/doyle.png)

4. **Optional admin controls** · `settings.py` and `admin.py`

   ```python
   INSTALLED_APPS += ["django_abx_search.change_list"]
   ```

   ```python
   from django.contrib import admin


   class InvoiceAdmin(admin.ModelAdmin):
       change_list_template = "django_abx_search/change_list/change_list.html"
       list_display = ("number", "customer", "status")
       search_fields = ("number", "customer__name")
       list_filter = ("status",)
   ```

   The [Flat Pages admin](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py) offers **Access** actions for selected pages or all matches.

   ![Django admin with two selected flat pages and the Access dropdown](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/actions.png)

   [Action groups](#action_buttonshtml) · [Selection across pages](#selection_menuhtml) · [Mobile controls](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/mobile.png)

[Django query expressions](https://docs.djangoproject.com/en/5.2/ref/models/expressions/) · [Django admin filters](https://docs.djangoproject.com/en/5.2/ref/contrib/admin/filters/) · [django-filter](https://pypi.org/project/django-filter/) · [Haystack](https://github.com/django-haystack/django-haystack) · [Smart folders](https://github.com/ArchiveBox/django-smart-folders) · [Rules engine](https://github.com/ArchiveBox/django-rules-engine) · [ArchiveBox search views](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/search/views.py)

## API Reference

[Search box](#search_field) · [Query syntax](#fieldvalue) · [Database search](#sqlsearch) · [Indexes](#search_content_ids) · [Page links](#django_abx_searchpaginationhtml) · [Live results](#search_stream_response) · [Admin](#change_list_template)

### `search_field`

- **[Search field](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/templatetags/search_field.py)** · `name` sets the query parameter (default `q`). `scope_label` displays the current folder or collection next to the editable text.
- **Suggestions** · Add `choices` to a field for a fixed list. For live suggestions, set `suggestions` to a view URL. The browser sends `operator` and `prefix`. Return JSON with a `values` list the current user can see.
- **Aliases** · Add `"aliases": ["by"]` to the author field and pass `aliases={"by": "author"}` to `parse`.
- `list_fields` offers suggestions for each value in a list such as `language:en,fr`.
- `lookups` and `examples` help users discover Django comparisons such as `title__icontains:world`. [View and suggestion endpoint](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py) · [Search template](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/books.html)

![Autocomplete offers three matching titles as the reader types title:Adve on a phone](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/input/titles.png)

### `field:value`

The [parser](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L66) returns a single condition or a group of conditions. Spaces mean `AND`. Parentheses group alternatives, and `~` excludes a term or group.

- `operators` names searchable fields. Check Django lookup paths like `title__exact` against the allowed fields before filtering.
- `substring(field, term)` matches punctuation literally and honors `^` and `$` at unquoted edges. Uppercase letters trigger case-sensitive matching for ordinary text.
- `external_query(query, {"library": "branch"})` separates the provider, selected sources and search text. For `branch:central author:Austen`, the library provider gets the source `central` and query `author:Austen`.

### `SQLSearch`

[`SQLSearch`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/search.py) combines the parsed query with a function for turning each condition into a Django `Q` filter.

- `sql_queryset()` returns matching records when Django can evaluate the whole query.
- `stream_queryset(matches)` yields matching IDs in the requested order. Set `stop_event` to cancel a search.
- For terms that need an index, return `None` from the condition function. `confirm_postings(ids, word)` checks incoming IDs against the complete expression and the original queryset.
- With `count_field="author"`, `author_count__gt:2` selects authors with more than two matching books before pagination.

![Finding books by H. G. Wells and streaming their IDs in title order](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/language/sql.png)

### `search_content_ids`

- Register [search providers](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/providers.py) by name. Each declares an `enabled_key` and whether it scans records with `config.search_scan`.
- [`get_backend(backends, config)`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py) prefers the enabled `SEARCH_BACKEND_ENGINE`, then tries registration order. Full scans become eligible when all indexes are disabled and any configured provider is registered.
- Implement `search_content_ids(query, *, environ, timeout, stop_event)` to yield matching IDs, or `search_word_pages` for single-word searches in batches.

### `filter_search_ids`

An index can include records outside the current user’s collection. Apply its IDs to the queryset the user may see, keeping the engine’s ranking.

```python
from django_abx_search.backends import filter_search_ids

matches = filter_search_ids(books, ids, ranked=True).order_by("search_rank")
```

![The author filter keeps three of four IDs in the order the index returned them](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/backends/ranked.png)

- `iter_query_search_ids` removes duplicates before applying a result limit.
- `ranked_page_ids` counts visible matches when skipping to a page.
- `prioritize_metadata_matches` combines metadata and full-text matches. With up to 500 IDs per search, it can put title and author matches first.

### `django_abx_search/pagination.html`

- **Numbered pages** · Pass an ordered queryset and page size to [`AcceleratedPaginator`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py). The [list view](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py) builds page URLs that keep the search text.
- **Next and Previous** · `queryset_page` can fetch one extra row to check for another page. `queryset_page_count` puts a time limit on an optional total.
- **Batch work** · [`PagedQuerySet.paged_iterator()`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/models.py) finishes each database read before yielding a batch for processing.

The [page template](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/templates/django_abx_search/pagination.html) shows fewer links on phones. Override `controls` or `summary` to change the navigation or page count.

![Page five of ten with Previous, Next and compact page links](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/pagination/compact.png)

### `search_stream_response`

Return [`search_stream_response`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py) from a Django view served over ASGI. Pass an iterator that yields matching IDs and checks the cancellation event when the browser disconnects.

- **Live rows** · Pass `render_fragment` and `progress=SearchProgress()` to send HTML and counts together. Yield `SearchPreview(pk)` while sorting or `SearchCount(total)` when the total is already known.
- **Progress** · [`SearchProgress`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/progress.py) reports the current step, provider and number of records checked.
- **Remote records** · Use `external_search_stream_response` for a remote catalog or `extra_results` to append related rows separately from the local selection.
- **Bulk actions** · Use a cache key specific to the user, query, sort order and filters. `search_state(request, key)` returns matching IDs and completion flags for 60 seconds after each update. Check current access and completion before acting on all matches.

### `readSearchStream`

Load [the browser script](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/static/django_abx_search/search_stream.js) in the [results page](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/stream.html). Pass the response from `fetch()` to `readSearchStream`. Match HTML rows by `data-result-id` to keep their checkboxes selected as they move.

```js
const progress = searchProgress(20);
await readSearchStream(response, progress, async fragment => {
    syncSearchRows(rows, searchFragment(await fragment.text()));
});
```

### `changelistSearch`

`changelistSearch(options)`

Call once when the search form and results are on the page. Supply `fetchSearch` to request results
from the Django view and `pageSize` for progress reporting. The returned function runs a search for a form.

A new search replaces the query in the address bar and cancels the previous request. As results arrive,
the browser updates rows, counts and pagination. Set `readOnly: true` for a list without admin actions
or `infiniteScroll: true` to load subsequent pages on scroll.

### `change_list_template`

The [admin list](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/change_list.html) uses Django’s current search, filters, ordering and allowed actions. It remembers when a user collapses the filter panel.

| Customize | Template blocks |
|---|---|
| [Search toolbar](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/search_form.html) | `toolbar_tools`, `search_input`, `search_count` |
| [List and filters](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/change_list_panel.html) | `before_form`, `after_form`, `result_list`, `filters` |
| [Actions and selection count](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/actions.html) | `action_buttons`, `action_summary` |

![Four results match both the search for form and the selected site](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/filters.png)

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
- **Custom buttons** · Extend [action_buttons.html](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/action_buttons.html)
  and override `action_button`. Use `value` for the action name, `label` for its caption and
  `{{ block.super }}` for the standard control.

### `selection_menu.html`

The [selection menu](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/selection_menu.html)
switches between the current page and every record matching the filters. Django reads the
`select_across` field when the user submits an action.

![All 24 flat pages selected across three pages of results](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/select_across.png)
