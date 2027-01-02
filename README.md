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

   In the [Flat Pages admin](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py), search by title or URL and filter by site. The counts show how many pages match and how many are selected.

   ![The Flat Pages toolbar groups filters, search, Add flat page and selection counts on one line](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/toolbar.png)

   Selecting a row hides **Add flat page** and reveals bulk actions. Use **Delete** to review the selected pages before deleting them, or open the [**Access** menu](#action_buttonshtml) to require login or allow public access.

   ![Two of four matching pages selected, with Delete and the Access menu available](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/actions.png)

   On a phone, tap the count to [select this page or all matches](#selection_menuhtml), clear the selection or change filters.

   <img align="top" width="48%" alt="Before selection, the count and Add button flank the mobile search field" src="https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/mobile_toolbar.png">
   <img align="top" width="48%" alt="With eight rows selected, the count opens options for all 24 matches and the Add button is hidden" src="https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/mobile.png">

[Django query expressions](https://docs.djangoproject.com/en/5.2/ref/models/expressions/) · [Django admin filters](https://docs.djangoproject.com/en/5.2/ref/contrib/admin/filters/) · [django-filter](https://pypi.org/project/django-filter/) · [Haystack](https://github.com/django-haystack/django-haystack) · [Smart folders](https://github.com/ArchiveBox/django-smart-folders) · [Rules engine](https://github.com/ArchiveBox/django-rules-engine) · [ArchiveBox search views](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/search/views.py)

## API Reference

[`field:value`](#fieldvalue) · [`search_content_ids`](#search_content_ids) · [`django_abx_search/pagination.html`](#django_abx_searchpaginationhtml) · [`readSearchStream`](#readsearchstream) · [`syncSearchRows`](#syncsearchrows) · [`changelistSearch`](#changelistsearch) · [`change_list_template`](#change_list_template) · [`change_list_panel.html`](#change_list_panelhtml) · [`search_form.html`](#search_formhtml) · [`filters.html`](#filtershtml) · [`actions.html`](#actionshtml) · [`action_buttons.html`](#action_buttonshtml) · [`action_summary.html`](#action_summaryhtml) · [`selection_menu.html`](#selection_menuhtml)

- `backends` · [`normalize_uuid`](#normalize_uuid) · [`normalize_search_backend_name`](#normalize_search_backend_name) · [`get_available_backends`](#get_available_backends) · [`get_backend`](#get_backend) · [`iter_backend_content_ids`](#iter_backend_content_ids) · [`iter_query_search_ids`](#iter_query_search_ids) · [`prefetch_pages`](#prefetch_pages) · [`ranked_page_ids`](#ranked_page_ids) · [`iter_filtered_search_result_ids`](#iter_filtered_search_result_ids) · [`filter_search_ids`](#filter_search_ids) · [`prioritize_metadata_matches`](#prioritize_metadata_matches)
- `change_list.pagination` · [`read_page_ids`](#read_page_ids) · [`PagedChangeList`](#pagedchangelist)
- `change_list.results` · [`ResultRows`](#resultrows) · [`result_context`](#result_context) · [`search_rows_response`](#search_rows_response)
- `change_list.search` · [`SearchAdminMixin`](#searchadminmixin)
- `change_list.templatetags.admin_change_list` · [`admin_search_field`](#admin_search_field) · [`render_search_form`](#render_search_form) · [`compact_count`](#compact_count) · [`action_buttons`](#action_buttons)
- `language` · [`Term`](#term) · [`Expr`](#expr) · [`parse`](#parse) · [`leaves`](#leaves) · [`simplify`](#simplify) · [`has_uppercase`](#has_uppercase) · [`literal_pattern`](#literal_pattern) · [`json_substring_guard`](#json_substring_guard) · [`ConfigContains`](#configcontains) · [`InsensitiveLiteral`](#insensitiveliteral) · [`substring`](#substring) · [`positive_terms`](#positive_terms) · [`sql_predicate_bounds`](#sql_predicate_bounds) · [`sql_bounds`](#sql_bounds) · [`external_query`](#external_query)
- `language.execution` · [`ProviderSearch`](#providersearch)
- `language.search` · [`SQLSearch`](#sqlsearch)
- `pagination.db` · [`preview_timed_out`](#preview_timed_out) · [`preview_query_budget`](#preview_query_budget)
- `pagination.models` · [`PagedQuerySet`](#pagedqueryset)
- `pagination.paginators` · [`sql_predicate_cost`](#sql_predicate_cost) · [`queryset_page_count`](#queryset_page_count) · [`AcceleratedPaginator`](#acceleratedpaginator) · [`hydrate_page`](#hydrate_page) · [`field_has_index`](#field_has_index) · [`indexed_order_field`](#indexed_order_field) · [`indexed_scope_page`](#indexed_scope_page) · [`queryset_page`](#queryset_page) · [`direct_queryset_page`](#direct_queryset_page) · [`has_correlated_lookup`](#has_correlated_lookup) · [`iter_queryset_page`](#iter_queryset_page)
- `pagination.prefetch` · [`CandidateRowPredicate`](#candidaterowpredicate) · [`prefetch_sql`](#prefetch_sql) · [`indexed_predicate`](#indexed_predicate) · [`iter_ranked_ids`](#iter_ranked_ids)
- `pagination.search` · [`QuerySetSearch`](#querysetsearch)
- `stream` · [`IncompleteSearch`](#incompletesearch) · [`search_cache_key`](#search_cache_key) · [`sql_page_key`](#sql_page_key) · [`search_state`](#search_state) · [`SearchResultCache`](#searchresultcache) · [`search_fragment_due`](#search_fragment_due) · [`search_worker`](#search_worker) · [`SearchPreview`](#searchpreview) · [`SearchCount`](#searchcount) · [`render_search_fragment`](#render_search_fragment) · [`external_search_stream_response`](#external_search_stream_response) · [`search_stream_response`](#search_stream_response) · [`search_row_cursor`](#search_row_cursor)
- `stream.progress` · [`SearchProgress`](#searchprogress)
- `stream.queryset` · [`RankedIds`](#rankedids) · [`iter_search_matches`](#iter_search_matches)
- `templatetags.search_field` · [`search_field`](#search_field)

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

- Register [search providers](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/providers.py) by name. Each declares an `enabled_key` and whether it scans records with `config.search_scan`.
- [`get_backend(backends, config)`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py) prefers the enabled `SEARCH_BACKEND_ENGINE`, then tries registration order. Full scans become eligible when all indexes are disabled and any configured provider is registered.
- Implement `search_content_ids(query, *, environ, timeout, stop_event)` to yield matching IDs, or
  `search_word_pages` for single-word searches in batches.

### `django_abx_search/pagination.html`

- **Numbered pages** · Pass an ordered queryset and page size to [`AcceleratedPaginator`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py). The [list view](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py) builds page URLs that keep the search text.
- **Next and Previous** · `queryset_page` can fetch one extra row to check for another page.
  `queryset_page_count` puts a time limit on an optional total.
- **Batch work** · [`PagedQuerySet.paged_iterator()`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/models.py) finishes each database read before yielding a batch for processing.

The [page template](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/templates/django_abx_search/pagination.html) shows fewer links on phones. Override `controls` or `summary` to change the navigation or page count.

![Page five of ten with Previous, Next and compact page links](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/pagination/compact.png)

### `readSearchStream`

Load [the browser script](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/static/django_abx_search/search_stream.js) in the [results page](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/stream.html). Pass the response from `fetch()` to `readSearchStream`. Match HTML rows by `data-result-id` to keep their checkboxes selected as they move.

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
[See the complete form and callback](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/stream.html).

### `changelistSearch`

`changelistSearch(options)`

Call once when the search form and results are on the page. Supply `fetchSearch` to request results
from the Django view and `pageSize` for progress reporting. The returned function runs a search for a form.

A new search replaces the query in the address bar and cancels the previous request. As results arrive,
the browser updates rows, counts and pagination. Set `readOnly: true` for a list without admin actions
or `infiniteScroll: true` to load subsequent pages on scroll.

### `change_list_template`

Set `change_list_template = "django_abx_search/change_list/change_list.html"` on a `ModelAdmin`
to put search, filters, Add and the selection count in the same [admin list](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/change_list.html)
toolbar. Selecting a row makes the permitted bulk actions available. Django still controls
the model’s change form and user permissions.

| Customize | Template blocks |
|---|---|
| [Search toolbar](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/search_form.html) | `toolbar_tools`, `search_input`, `search_count`, `changelist_tools` |
| [List and filters](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/change_list_panel.html) | `before_form`, `after_form`, `result_list`, `filters` |
| [Actions and selection count](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/actions.html) | `action_buttons`, `action_summary` |

![Four results match both the search for form and the selected site](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/filters.png)

### `change_list_panel.html`

Use the [panel](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/change_list_panel.html)
with Django’s current change list in `cl`. Override `before_form` or `after_form` to put content
outside the action form. Override `result_list` to change how matching records appear or `filters`
to replace the filter panel.

### `search_form.html`

Add [SearchAdminMixin](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/search.py) before `admin.ModelAdmin`
to offer field comparisons in the same search box. With `search_fields = ("title", "url")`,
type `title__` to see comparisons or enter `title__istartswith:Creating ~url:archive`.
Set `search_operator_fields` to restrict which fields accept comparisons. A provider returned
by `get_search_backend(request)` can handle a term with `search_model(queryset, term)`.
Return a Django `Q` condition, or return `None` to use the field’s database lookup.

The [search_form tag](#render_search_form) keeps active filters when a new search starts
and returns to the first page. To customize the [toolbar](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/search_form.html),
override `search_input` for a custom field or `changelist_tools` for links beside Add.
Include `{{ block.super }}` to keep Django’s existing links.

### `filters.html`

The [filter panel](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/filters.html)
renders the filters Django builds for this request. Choosing a filter changes the query string.
The browser stores the panel’s open or closed state separately.

### `actions.html`

The [action toolbar](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/actions.html)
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
- **Mobile** · Set `mobile_action_icons = True` to fit up to three icons beside search on phones. Four or more buttons share an Actions menu. Groups with their own menus use a second row when selected.
  Buttons and menus keep their accessible names.
- **Custom buttons** · Extend [action_buttons.html](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/action_buttons.html)
  and override `action_button`. Use `value` for the action name, `label` for its caption and
  `{{ block.super }}` for the standard control.

### `action_summary.html`

The [summary](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/action_summary.html)
reads the number of matches from `cl`. As users check rows, the browser updates the selected count.

### `selection_menu.html`

The [selection menu](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/selection_menu.html)
switches between the current page and every record matching the filters. Django reads the
`select_across` field when the user submits an action.

![All 24 flat pages selected across three pages of results](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/select_across.png)

### `normalize_uuid`

[`from django_abx_search.backends import normalize_uuid`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L17)

```python
def normalize_uuid(value) -> str | None: ...
```

Return a compact UUID string from a search provider result.

### `normalize_search_backend_name`

[`from django_abx_search.backends import normalize_search_backend_name`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L27)

```python
def normalize_search_backend_name(backend_name: str | None) -> str: ...
```

Return a lowercase backend name with spaces trimmed and hyphens replaced by underscores. `None` becomes an empty string.

### `get_available_backends`

[`from django_abx_search.backends import get_available_backends`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L32)

```python
def get_available_backends(backends, config) -> dict: ...
```

### `get_backend`

[`from django_abx_search.backends import get_backend`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L49)

```python
def get_backend(backends, config): ...
```

Call once per search to select a provider from the mapping of names to backends.

The enabled provider named by `SEARCH_BACKEND_ENGINE` takes priority, followed by registration
order. Scans are excluded when an indexed provider is enabled or the configured provider is missing.
Returns `None` if no provider qualifies.

### `iter_backend_content_ids`

[`from django_abx_search.backends import iter_backend_content_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L61)

```python
def iter_backend_content_ids(
    backend, query, *, environ, timeout, stop_event=None, paginate_words=False, progress=None, backend_name=None
): ...
```

Pass the selected backend and search text to get an iterator of matching record IDs. A provider that
cannot run this query returns no iterator (`None`).

The backend receives your environment and timeout in seconds. For a single word,
`paginate_words=True` and a cancellation event also support providers that implement
`search_word_pages`.

### `iter_query_search_ids`

[`from django_abx_search.backends import iter_query_search_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L114)

```python
def iter_query_search_ids(ids, *, max_results=None): ...
```

Wrap a provider’s result iterator to keep only distinct IDs in discovery order. The wrapper closes the
source when exhausted, closed or stopped at `max_results`.

### `prefetch_pages`

[`from django_abx_search.backends import prefetch_pages`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L131)

```python
@contextmanager
def prefetch_pages(pages, ready): ...
```

### `ranked_page_ids`

[`from django_abx_search.backends import ranked_page_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L164)

```python
def ranked_page_ids(scope, ids, *, start, size, normalize=None): ...
```

Use this in a list view to display ranked search results. It checks IDs against the user’s `scope`
queryset and returns up to `size` primary keys after skipping `start` visible matches.

### `iter_filtered_search_result_ids`

[`from django_abx_search.backends import iter_filtered_search_result_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L184)

```python
def iter_filtered_search_result_ids(iterator, queryset, *, normalize=None, batch_size=512, flush_max_delay=0.05): ...
```

Use this before displaying a stream of results from an external index. It checks the IDs against a
queryset the user may see and yields each visible ID once in provider order.

### `filter_search_ids`

[`from django_abx_search.backends import filter_search_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L251)

```python
def filter_search_ids(scope, ids, *, ranked=False): ...
```

An index can include records outside the current user’s collection. Apply its IDs to the queryset the user
may see, keeping the engine’s ranking.

```python
from django_abx_search.backends import filter_search_ids

matches = filter_search_ids(books, ids, ranked=True).order_by("search_rank")
```

![The author filter keeps three of four IDs in the order the index returned them](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/backends/ranked.png)

- [`iter_query_search_ids`](#iter_query_search_ids) removes duplicates before applying a result limit.
- [`ranked_page_ids`](#ranked_page_ids) counts visible matches when skipping to a page.
- [`prioritize_metadata_matches`](#prioritize_metadata_matches) combines metadata and full-text matches. With up to 500 IDs per search, it
  can put title and author matches first.

### `prioritize_metadata_matches`

[`from django_abx_search.backends import prioritize_metadata_matches`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L282)

```python
def prioritize_metadata_matches(
    base_queryset: QuerySet,
    metadata_queryset: QuerySet,
    fulltext_queryset: QuerySet,
    *,
    ordering: list[str] | tuple[str, ...] | None = None,
) -> QuerySet: ...
```

Combine matches from metadata and full-text search within one queryset.

Pass `ordering` to sort metadata matches first, then use those fields to break ties.
This reads up to 501 IDs from each search immediately. For large result sets Django
uses subqueries and applies the requested ordering without a rank.

### `read_page_ids`

[`from django_abx_search.change_list.pagination import read_page_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/pagination.py#L11)

```python
def read_page_ids(
    queryset: QuerySet,
    root: QuerySet,
    offset: int,
    limit: int,
    *,
    streamed: Sequence | None = None,
    sql_search: bool = False,
    ranked_page: Callable[[int, int], Sequence | None] | None = None,
    ranked_count: int | None = None,
    pending: bool = False,
    row_count: Callable[[], int] | None = None,
) -> Sequence: ...
```

Read a page of matching primary keys in display order.

Start with the records the user can see (`root`). Apply the search and ordering
to get `queryset`. Both queries should return just primary keys. For example,
fetch the third and fourth books by Jane Austen in title order.

```python
root = books.values_list("pk", flat=True)
matches = root.filter(author="Jane Austen").order_by("title", "pk")
ids = read_page_ids(matches, root, offset=2, limit=2)
```

Pass `streamed` to slice IDs already collected in order. A `ranked_page(offset, limit)`
callback can return cached IDs or `None` to let the database supply the page.
Use `sql_search=True` to prefer database ordering over cached rankings.

### `PagedChangeList`

[`from django_abx_search.change_list.pagination import PagedChangeList`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/pagination.py#L61)

```python
class PagedChangeList(ChangeList):
    def load_page(
        self,
        request: HttpRequest,
        *,
        read_page: Callable[[int, int], Sequence] | None = None,
        cached_ids: Sequence | None = None,
        scope: QuerySet | None = None,
        preview: bool = False,
        pending: bool = False,
        confirmed: int | None = None,
        external: Callable[[], Sequence[dict]] | None = None,
    ) -> Sequence: ...

    def set_page_links(self, *, has_next: bool, numbered: bool = True) -> None: ...
```

Show a page of Django admin results before counting every match.

The change list reads one extra primary key to check for a next page, then
loads only the records on screen. With four rows per page, a fifth match
lets the [pagination template](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/pagination.html)
show `5+` and a Next link.

```python
from django.contrib import admin
from django_abx_search.change_list.pagination import PagedChangeList
from django_abx_search.pagination.paginators import AcceleratedPaginator


class BookChangeList(PagedChangeList):
    def get_results(self, request):
        self.load_page(request)
        self.display_result_count = self.observed_count
        self.result_count_cached = False
        self.set_page_links(has_next=self.has_next_page)


class BookAdmin(admin.ModelAdmin):
    list_per_page = 4
    paginator = AcceleratedPaginator
    show_full_result_count = False

    def get_changelist(self, request, **kwargs):
        return BookChangeList
```

See the [book admin](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py) and its [panel](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/admin/catalog/book/panel.html)
for a complete example with search and ordering.

#### `PagedChangeList.load_page`

```python
def load_page(
    self,
    request: HttpRequest,
    *,
    read_page: Callable[[int, int], Sequence] | None = None,
    cached_ids: Sequence | None = None,
    scope: QuerySet | None = None,
    preview: bool = False,
    pending: bool = False,
    confirmed: int | None = None,
    external: Callable[[], Sequence[dict]] | None = None,
) -> Sequence: ...
```

Fill `self.result_list` and return the IDs read, including the next ID for a full page.

Supply `read_page(offset, limit)` for a custom source of IDs. A preview
(`preview=True`) returns only the first record’s ID and sets `preview_has_more` if
another is ready. Rows from `external()` follow local matches in pagination
and stay outside the selection count and bulk actions.

#### `PagedChangeList.set_page_links`

```python
def set_page_links(self, *, has_next: bool, numbered: bool = True) -> None: ...
```

Build Previous and Next links that keep the current search, filters and sort order.

Set `display_result_count` and `result_count_cached` first. Numbered links appear
when the total is exact or cached. Use `numbered=False` to skip them.

### `ResultRows`

[`from django_abx_search.change_list.results import ResultRows`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/results.py#L17)

```python
class ResultRows(Generic[T]):
    def __init__(
        self,
        admin: ModelAdmin,
        names: Sequence[str],
        *,
        links: Container[str] | None,
        url_for_result: Callable[[T], str],
        preserved_filters: str = "",
        classes: Mapping[str, str] | None = None,
    ): ...

    def headers(self) -> list[dict]: ...

    def render(self, objects: Iterable[T]) -> list[ResultList]: ...
```

Build Django admin table rows from display methods such as `book_title` and `byline`.

Use this when every column in `list_display` names a method on the model admin.
Create the table once per request and reuse it as more results arrive.

```python
table = ResultRows(
    cl.model_admin,
    cl.list_display,
    links=cl.list_display_links,
    url_for_result=cl.url_for_result,
    preserved_filters=cl.preserved_filters,
)
rows = table.render(cl.result_list)
```

Here `cl` is Django’s change list. Passing its filters keeps the search in place
when a reader opens a record and returns to the list.

#### `ResultRows.headers`

```python
def headers(self) -> list[dict]: ...
```

Use each method’s `@admin.display(description="Title")` text as a plain column heading.

For sortable headings, use [`result_context`](#result_context) instead.

#### `ResultRows.render`

```python
def render(self, objects: Iterable[T]) -> list[ResultList]: ...
```

Render one row per object in order, linking the columns named in `links` to the change form.

### `result_context`

[`from django_abx_search.change_list.results import result_context`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/results.py#L90)

```python
def result_context(cl: ChangeList, cached_rows: list | None, cached_filters: str | None) -> dict: ...
```

Build sortable column headings for the current search while reusing rendered rows.

Pass rows for the same records in the same order, together with the
`cl.preserved_filters` value used to render them. If the filters changed, this
updates the links in those rows in place. Supply the rows as `results` for
Django’s `admin/change_list_results.html` template.

```python
context = result_context(cl, rows, cached_filters)
context["results"] = rows
```

### `search_rows_response`

[`from django_abx_search.change_list.results import search_rows_response`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/results.py#L118)

```python
def search_rows_response(
    request: HttpRequest, response: HttpResponse, *, template_name: str, header_prefix: str = "X-Search-", infinite_scroll: bool = False
) -> HttpResponse: ...
```

Send new rows as a search progresses so existing rows can stay on screen.

In `ModelAdmin.changelist_view`, pass Django’s response and a template that
renders `{% result_list additions %}` after loading `admin_list`.

```python
def changelist_view(self, request, extra_context=None):
    response = super().changelist_view(request, extra_context)
    return search_rows_response(request, response, template_name="admin/catalog/book/rows.html", infinite_scroll=True)
```

The [book change list](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py) uses [`search_row_cursor`](#search_row_cursor) to check how
many leading rows still match the browser’s last page. If the order changes
from the first row, the browser gets the full page again. With infinite
scrolling enabled, the [rows template](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/admin/catalog/book/rows.html)
can also supply the next page while the search form stays in place.

### `SearchAdminMixin`

[`from django_abx_search.change_list.search import SearchAdminMixin`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/search.py#L23)

```python
class SearchAdminMixin:
    def get_search_backend(self, request) -> object | None: ...

    def get_search_operators(self, request): ...

    def get_search_results(self, request, queryset, search_term): ...
```

Add field comparisons to an existing ModelAdmin with `search_fields`.

For `search_fields = ("title", "author__name")`, type `title__` to choose a
comparison or search for `title:django ~author__name__iexact:anonymous`.
Ordinary text still uses the admin's own search. A backend can implement
`search_model(queryset, term)` and return a Q condition for an individual
term, or return None to use the Django lookup. The queryset carries the
model and the current user's scope.

#### `SearchAdminMixin.get_search_backend`

```python
def get_search_backend(self, request) -> object | None: ...
```

Return a provider supporting search_model(queryset, term), or use Django alone.

### `admin_search_field`

[`from django_abx_search.change_list.templatetags.admin_change_list import admin_search_field`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templatetags/admin_change_list.py#L16)

```python
@register.inclusion_tag("django_abx_search/field.html", takes_context=True)
def admin_search_field(context, cl): ...
```

Render the operator editor with the fields this admin allows for the current request.

### `render_search_form`

[`from django_abx_search.change_list.templatetags.admin_change_list import render_search_form`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templatetags/admin_change_list.py#L32)

```python
@register.simple_tag(takes_context=True, name="search_form")
def render_search_form(context, cl, template_name="django_abx_search/change_list/search_form.html"): ...
```

Render the search toolbar for the current Django admin change list (`cl`).

The default panel calls this tag. In a custom panel, load it after `admin_list`
so the toolbar includes the Filters button and the model’s Add link when available.

```django
{% load search_form from admin_change_list %}
{% search_form cl %}
```

Pass a second argument to use a template that extends `django_abx_search/change_list/search_form.html`.
The tag keeps the current user’s permissions and popup settings available to the template.

### `compact_count`

[`from django_abx_search.change_list.templatetags.admin_change_list import compact_count`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templatetags/admin_change_list.py#L54)

```python
@register.filter
def compact_count(value: int | str | None) -> str: ...
```

Shorten a record count for a narrow button.

`{{ count|compact_count }}` displays `1250` as `1.3k`. Keep the full count in the
button’s accessible label so screen readers announce the exact number.

### `action_buttons`

[`from django_abx_search.change_list.templatetags.admin_change_list import action_buttons`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templatetags/admin_change_list.py#L71)

```python
@register.filter
def action_buttons(choices, form): ...
```

Turn the actions Django allows for this request into buttons and menus.

In a custom action template, loop over `action_choices|action_buttons:action_form`.
Each entry contains a name, a label and either a list of menu choices or `None`
for a single button. Use `action_groups` and `action_labels` on the
[action form](#action_buttonshtml) to group actions such as “Require login” and
“Allow public access” under “Access”.

### `Term`

[`from django_abx_search.language import Term`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L13)

```python
@dataclass(frozen=True)
class Term:
    field: str
    value: str
    items: tuple = ()
    lookups: tuple[str, ...] = ()
    raw: str = field(default="", compare=False, repr=False)

    @property
    def lookup(self): ...

    def comparison(self, lookup, *, insensitive=False): ...

    def literal(self, *, before="\\A", after="\\Z", padding=""): ...

    def operands(self): ...
```

One search condition. For `author:"Jane Austen"`, `field` is `author` and `value` is
`Jane Austen`. Plain text uses the field `word` and a quoted phrase uses `literal`.
For list fields, iterate `term.operands()` to keep quoted commas and each value’s anchors intact.

### `Expr`

[`from django_abx_search.language import Expr`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L54)

```python
@dataclass(frozen=True)
class Expr:
    op: str
    args: tuple
```

A group of search conditions. For `author:Wells OR author:Twain`, `op` is `"or"` and
`args` contains two terms. Groups can nest, so `~(author:Wells OR author:Twain)` wraps
that group in a `"not"` expression. A space between conditions means `"and"`.

### `parse`

[`from django_abx_search.language import parse`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L70)

```python
def parse(source, *, django=False, operators=(), aliases=None, list_fields=(), text_field=None): ...
```

Turn a search string into one [`Term`](#term) or a tree of [`Expr`](#expr) groups. Pass the field names
supported by the view in `operators`. An alias lets readers use a shorter name for a field.

```python
from django_abx_search.language import parse

term = parse('by:"Jane Austen"', operators={"author"}, aliases={"by": "author"})
assert (term.field, term.value) == ("author", "Jane Austen")

languages = parse("language:en,fr", operators={"language"}, list_fields={"language"})
assert [item.value for item in languages.operands()] == ["en", "fr"]
```

An unquoted `^` at the start of a value selects `startswith`, a trailing `$` selects
`endswith`, and both together select `exact`. Pass the term to [`substring()`](#substring) to apply
these comparisons. For example, `title:^"The Adventures"` matches titles starting with that phrase.

Handle a blank search before calling `parse()`. Empty or malformed queries raise `ValueError`.
Django lookup paths such as `title__icontains` can parse even when absent from `operators`.
Check the permitted fields and comparisons before building a database filter.

### `leaves`

[`from django_abx_search.language import leaves`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L216)

```python
def leaves(node): ...
```

Walk a parsed query when your view needs to resolve each condition separately. The iterator yields
terms in input order, including excluded terms.

### `simplify`

[`from django_abx_search.language import simplify`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L229)

```python
def simplify(node, values): ...
```

After checking some conditions, pass their terms and boolean results as a mapping. The result is a
smaller query or a boolean if the answer is already known.

### `has_uppercase`

[`from django_abx_search.language import has_uppercase`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L271)

```python
def has_uppercase(value): ...
```

Return whether a search value contains an uppercase letter. For `title:world` the
value is `world`, so [`substring()`](#substring) can also find `World`.

### `literal_pattern`

[`from django_abx_search.language import literal_pattern`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L281)

```python
def literal_pattern(value): ...
```

Compile a regular expression that matches the text literally. Uppercase letters make the match case-sensitive.

### `json_substring_guard`

[`from django_abx_search.language import json_substring_guard`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L287)

```python
def json_substring_guard(column, params, needles, *, match_case, keys_only=False): ...
```

### `ConfigContains`

[`from django_abx_search.language import ConfigContains`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L321)

```python
class ConfigContains(Func):
    def __init__(self, field, term): ...

    def as_sql(self, compiler, connection, function=None, template=None, arg_joiner=None, **extra_context): ...
```

Match a literal or parsed [`Term`](#term) against scalar values throughout a JSON field. For example,
`Q(ConfigContains("config", term))` searches nested values without requiring a fixed JSON path.

### `InsensitiveLiteral`

[`from django_abx_search.language import InsensitiveLiteral`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L362)

```python
class InsensitiveLiteral(Func):
    def __init__(self, *expressions, **extra): ...

    def as_sql(self, compiler, connection, function=None, template=None, arg_joiner=None, **extra_context): ...

    def as_sqlite(self, compiler, connection, **extra_context): ...
```

### `substring`

[`from django_abx_search.language import substring`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L385)

```python
def substring(field, value, *, match_case=None): ...
```

Build a Django `Q` condition that searches a field for literal text.
`books.filter(substring("title", "world"))` finds both *The Lost World* and
*The War of the Worlds*. Uppercase letters make an unanchored search case-sensitive.
Set `match_case=True` or `False` to override that choice.

Pass a parsed [`Term`](#term) to use anchors. In a plain string, `^` and `$` match those characters literally.

### `positive_terms`

[`from django_abx_search.language import positive_terms`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L417)

```python
def positive_terms(node, negated=False): ...
```

Yield terms that the search includes, skipping excluded terms. Use these to highlight matching text.

### `sql_predicate_bounds`

[`from django_abx_search.language import sql_predicate_bounds`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L429)

```python
def sql_predicate_bounds(predicate, max_cost, *, cost): ...
```

### `sql_bounds`

[`from django_abx_search.language import sql_bounds`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L452)

```python
def sql_bounds(node, sql, text=None, *, db=None, max_cost=None, cost=None, group=None): ...
```

Use before a slow external search to identify records the database can already confirm or rule out.

Map terms to Django `Q` conditions in `sql`. Omit terms still waiting for results. The returned pair
describes certain matches and possible matches. Either filter may be a boolean when all or no
records qualify.

### `external_query`

[`from django_abx_search.language import external_query`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L538)

```python
def external_query(query, providers): ...
```

Split a user's search into a provider name, a set of sources, and the remaining search text.

Pass a mapping of provider names to field names. For `{"library": "branch"}`, the query
`branch:central author:Austen` selects `library`, sources `{"central"}`, and `author:Austen`.
A query without a selector keeps its original text. Ambiguous selections raise `ValueError`
before any provider is contacted.

### `ProviderSearch`

[`from django_abx_search.language.execution import ProviderSearch`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/execution.py#L37)

```python
class ProviderSearch(SQLSearch, ABC):
    @abstractmethod
    @cached_property
    def backend(self) -> Any: ...

    @abstractmethod
    def provider(self, backend, terms, rows): ...

    @cached_property
    def env(self): ...

    def normalize(self, value): ...

    @cached_property
    def index(self): ...

    def content_ids(self, word, timeout): ...

    def ranked_metadata(self, terms, certain, scope): ...

    def queryset(self): ...

    def sqlite_scope_records(self, lookup, scope, term, environment, *, slots, backend, limit): ...

    def ranked_hits(self, scope, records, *, candidates=None, limit): ...

    def stream(self): ...

    def indexed_hits(self, stack, qs, flags, words, confirmed, ready_event): ...

    def word_postings(self, qs, flags, word, limit, confirmed): ...

    def page(self, page, flags, *, index_only=False, offset=None): ...
```

Combine database filters and full-text results within the original queryset.

Set backend to the selected provider. Add sufficient SQL matches for external
terms to evidence, and implement provider() to check unresolved candidates.
stream() yields primary keys. queryset() retains explicit ordering and exposes
search_partial when a provider or a time budget limited the result.

#### `ProviderSearch.backend`

```python
@abstractmethod
@cached_property
def backend(self) -> Any: ...
```

The selected search backend, or None when no index or scanner is enabled.

#### `ProviderSearch.provider`

```python
@abstractmethod
def provider(self, backend, terms, rows): ...
```

Yield (key, answers, scores) for candidates, with answers and scores keyed by term.
An omitted answer is unknown and cannot satisfy a negation.

### `SQLSearch`

[`from django_abx_search.language.search import SQLSearch`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/search.py#L18)

```python
class SQLSearch(QuerySetSearch):
    def __init__(
        self, scope, tree, predicate, *, count_field=None, group=None, stop_event=None, streaming=False, progress=None, reader_limit=None
    ): ...

    @staticmethod
    def key(pk, /): ...

    @cached_property
    def indexed_bounds(self): ...

    @cached_property
    def complete_sql_predicate(self): ...

    @cached_property
    def sql_priorities(self): ...

    def sql_queryset(self, *, ranked=False, settled=False): ...

    def stream_queryset(self, matches): ...

    def sql_operands(self): ...

    def confirm_postings(self, ids, word=None): ...
```

Apply a parsed search to a Django queryset. Start with the records the current user
can see. Supply a function that maps each allowed term to a Django `Q` condition.
`SQLSearch` combines those conditions according to the query’s grouping and negation.

For a queryset of books, find Jane Austen’s works excluding titles containing `Pride`.

```python
from django_abx_search.language import parse, substring
from django_abx_search.language.search import SQLSearch


def book_filter(term):
    if term.field == "author":
        return substring("author", term)
    if term.field in {"title", "word", "literal"}:
        return substring("title", term)
    raise ValueError("Unsupported search field")


tree = parse('author:"Jane Austen" ~title:Pride', operators={"author", "title"})
matches = SQLSearch(books, tree, book_filter).sql_queryset()
```

- [`sql_queryset()`](#sqlsearchsql_queryset) returns matching records when Django can evaluate the whole query.
- `stream_queryset(matches)` yields matching IDs in the requested order. Set `stop_event` to cancel a search.
- For terms that need an index, return `None` from the condition function. `confirm_postings(ids, word)`
  checks incoming IDs against the complete expression and the original queryset.
- With `count_field="author"`, `author_count__gt:2` selects authors with more than two matching books before
  pagination.

![Finding books by H. G. Wells and streaming their IDs in title order](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/language/sql.png)

#### `SQLSearch.sql_queryset`

```python
def sql_queryset(self, *, ranked=False, settled=False): ...
```

Return a lazy queryset for the whole expression, or `None` if some terms still need external results.

Set `ranked=True` to let a subclass’s `ranked_fields` and `priority_orderings` prioritize
indexed matches. For a ranked search that needs a preview, the first call returns `None`.
Use `settled=True` for the ordered queryset when serving later pages.

#### `SQLSearch.stream_queryset`

```python
def stream_queryset(self, matches): ...
```

Pass the queryset from [`sql_queryset()`](#sqlsearchsql_queryset) to read primary keys as the database finds them.
Explicit ordering takes precedence over early index matches. Set the search’s `stop_event`
to cancel further reads.

#### `SQLSearch.confirm_postings`

```python
def confirm_postings(self, ids, word=None): ...
```

Pass a page of primary keys from a search index and the [`Term`](#term) they match as `word`.
This records the term for each eligible ID and yields IDs that satisfy the full expression
within the original queryset. Later pages can confirm additional terms for the same ID.

### `preview_timed_out`

[`from django_abx_search.pagination.db import preview_timed_out`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/db.py#L5)

```python
def preview_timed_out(error): ...
```

Check whether a database error came from an interrupted SQLite statement or a cancelled PostgreSQL query.

### `preview_query_budget`

[`from django_abx_search.pagination.db import preview_query_budget`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/db.py#L12)

```python
@contextmanager
def preview_query_budget(using, milliseconds=200): ...
```

Use a `with` block to limit how long a preview query may run on the database alias `using`.

### `PagedQuerySet`

[`from django_abx_search.pagination.models import PagedQuerySet`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/models.py#L7)

```python
class PagedQuerySet(models.QuerySet):
    def paged_iterator(self, chunk_size: int = 500): ...
```

Use `objects = PagedQuerySet.as_manager()` on a model when a batch job needs to read and update many records.

Call `paged_iterator()` on a filtered queryset. It reads 500 records at a time by default and closes
each read before yielding the records. Use a unique, non-null ordering such as `pk` to resume from
the last row. Your job decides which records to update.

### `sql_predicate_cost`

[`from django_abx_search.pagination.paginators import sql_predicate_cost`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L18)

```python
def sql_predicate_cost(predicate): ...
```

### `queryset_page_count`

[`from django_abx_search.pagination.paginators import queryset_page_count`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L57)

```python
def queryset_page_count(queryset, *, milliseconds=200): ...
```

Call from a list view when displaying a total is optional. Return the matching row count or `None` if the query times out.

### `AcceleratedPaginator`

[`from django_abx_search.pagination.paginators import AcceleratedPaginator`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L69)

```python
class AcceleratedPaginator(Paginator):
    @cached_property
    def count(self) -> int: ...

    def page_links(self, page_num, page_url): ...
```

Create one paginator per list request with an ordered queryset and a page size.

Call `get_page()` with the requested number, then `page_links(page.number, page_url)` for links that
fit the screen. Your `page_url` function turns page numbers into URLs. The paginator caches the
total on first use.

### `hydrate_page`

[`from django_abx_search.pagination.paginators import hydrate_page`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L115)

```python
def hydrate_page(queryset: QuerySet, ids: Sequence, *, candidate_row: bool = False) -> list: ...
```

Load visible records in the order selected by the index or result stream.

### `field_has_index`

[`from django_abx_search.pagination.paginators import field_has_index`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L126)

```python
def field_has_index(field): ...
```

### `indexed_order_field`

[`from django_abx_search.pagination.paginators import indexed_order_field`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L134)

```python
def indexed_order_field(queryset): ...
```

### `indexed_scope_page`

[`from django_abx_search.pagination.paginators import indexed_scope_page`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L180)

```python
def indexed_scope_page(
    queryset: QuerySet, root: QuerySet, offset: int, limit: int, *, row_count: Callable[[], int] | None = None
) -> list | None: ...
```

Read ordered primary keys through SQLite indexes, or return None to use ordinary paging.

Pass flat primary-key querysets for the filtered scope and its base. A lazy row count
enables bounded probes for indexed filters. Omit it for an already ranked search.

### `queryset_page`

[`from django_abx_search.pagination.paginators import queryset_page`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L269)

```python
def queryset_page(queryset, *, base_queryset, start, size, count=None): ...
```

Fetch a page of filtered results when you need to offer a Next link without counting every match.

Pass the filtered queryset and its base queryset with the same output fields. Use a zero-based
`start` and ask for one more than the page size. An extra row means another page exists.

### `direct_queryset_page`

[`from django_abx_search.pagination.paginators import direct_queryset_page`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L278)

```python
def direct_queryset_page(queryset): ...
```

### `has_correlated_lookup`

[`from django_abx_search.pagination.paginators import has_correlated_lookup`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L287)

```python
def has_correlated_lookup(expression): ...
```

### `iter_queryset_page`

[`from django_abx_search.pagination.paginators import iter_queryset_page`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L303)

```python
def iter_queryset_page(queryset, *, base_queryset, start, size, count=None, chunk_size=128): ...
```

Yield one page of matches incrementally. Provide an exact `count` if you already have one to help choose how to read the page.
SQLite can sort the whole result before LIMIT. Probe the order index first
for dense results and leave the original queryset available for exports.
If an indexed exact count is already available, a small filtered scope
needs no speculative scan of unrelated rows. This is bounded by the same
maximum 1,000 * 8 candidates as the order-index probe below.

### `CandidateRowPredicate`

[`from django_abx_search.pagination.prefetch import CandidateRowPredicate`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/prefetch.py#L26)

```python
class CandidateRowPredicate(Func):
    def __init__(self, indexed, point, *, candidates=None, group=None): ...

    def get_cost_expressions(self): ...

    def as_sql(self, compiler, connection, function=None, template=None, arg_joiner=None, **extra_context): ...
```

### `prefetch_sql`

[`from django_abx_search.pagination.prefetch import prefetch_sql`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/prefetch.py#L47)

```python
@contextmanager
def prefetch_sql(rows, stop_event, ready, *, scope=None, concurrency=None, reader_limit=None): ...
```

Read SQL on its owning thread with bounded buffering and cancellation.

### `indexed_predicate`

[`from django_abx_search.pagination.prefetch import indexed_predicate`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/prefetch.py#L287)

```python
def indexed_predicate(model, predicate): ...
```

### `iter_ranked_ids`

[`from django_abx_search.pagination.prefetch import iter_ranked_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/prefetch.py#L317)

```python
def iter_ranked_ids(waves, ordering, *, limit=None, stop_event=None, parallel=False, progress=None): ...
```

Use this when some matches should appear before others, such as exact titles before partial titles.

Pass `waves` as a list of queryset and filter pairs in priority order. The iterator yields primary
keys once, sorting each group by `ordering` and stopping at `limit` if supplied.

### `QuerySetSearch`

[`from django_abx_search.pagination.search import QuerySetSearch`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/search.py#L17)

```python
class QuerySetSearch:
    def __init__(self, scope, *, stop_event=None, streaming=False, progress=None, reader_limit=None): ...

    def phase(self, name, provider="", **timing): ...

    def sql_rows(self, rows, *, activity="sql"): ...

    def active(self): ...

    @cached_property
    def index_probe_scope(self): ...

    def witnesses(self, predicate, *, indexed=False): ...

    def indexed_waves(self, predicate): ...

    def indexed_witnesses(self, predicate): ...

    def stream_sql(self, predicate, *, scope=None): ...

    def ranked_rows(self, scope, certain, tiers): ...

    def candidate_rows(self, ids, certain, possible): ...

    def candidate_pages(self, qs): ...

    def candidate_scope(self, necessary): ...

    def prefetch_matches(self, stack, ready, certain, *, possible, cheap, candidate_scope): ...

    def sql_pages(self, readers, *, ready=None, started=None): ...
```

Create one search per request with the queryset the user may see.

Call `stream_sql(condition)` with a Django `Q` filter to read matching primary keys as the database
finds them. The iterator tracks which IDs it has yielded to avoid duplicates. Set the supplied
`stop_event` to cancel the search.

### `IncompleteSearch`

[`from django_abx_search.stream import IncompleteSearch`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L25)

```python
class IncompleteSearch(Exception): ...
```

Raise this from your result iterator when it stops before checking all records. The stream marks the
cached IDs as partial so later requests can avoid treating them as a complete selection.

### `search_cache_key`

[`from django_abx_search.stream import search_cache_key`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L31)

```python
def search_cache_key(path: str, params: QueryDict, *, prefix: str, scope: dict, exclude=()) -> str: ...
```

Share search membership across presentation options within one access scope.

### `sql_page_key`

[`from django_abx_search.stream import sql_page_key`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L40)

```python
def sql_page_key(request, url: str, token: str, *, prefix: str) -> str: ...
```

### `search_state`

[`from django_abx_search.stream import search_state`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L49)

```python
def search_state(request, key, *, cache_alias="default", generation_header="X-Search-Generation"): ...
```

Call from a later request to read the matching IDs and the `done` and `partial` flags saved by [`search_stream_response`](#search_stream_response).

Use the same cache key. The request header selects a specific run, otherwise the latest run is used.
Missing or expired results return `None`. Check the user’s access again before acting on the IDs.

### `SearchResultCache`

[`from django_abx_search.stream import SearchResultCache`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L62)

```python
class SearchResultCache:
    def __init__(self, cache_key, generation, *, cache_alias="default"): ...

    async def publish(self): ...

    async def update(self, ids, done, partial, total=None): ...

    def refresh_due(self, now): ...
```

Publish matching IDs and counts for a single search generation. A superseded worker cannot replace the newer results.

### `search_fragment_due`

[`from django_abx_search.stream import search_fragment_due`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L92)

```python
def search_fragment_due(
    count, done, *, now, page_size, requested_sort, fragment_count, fragment_at, page_filled, indexed_match=False, page_token=None
): ...
```

### `search_worker`

[`from django_abx_search.stream import search_worker`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L106)

```python
@contextmanager
def search_worker(produce, *, using: str | None = "default", progress=None, thread_name="search", stream_max_delay=0.05): ...
```

Run produce(stop_event, emit) while the HTTP response consumes bounded batches.

### `SearchPreview`

[`from django_abx_search.stream import SearchPreview`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L169)

```python
@dataclass(frozen=True)
class SearchPreview:
    pk: object
```

Yield a primary key while its final position is still unknown so the browser can show an early match.

### `SearchCount`

[`from django_abx_search.stream import SearchCount`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L176)

```python
@dataclass(frozen=True)
class SearchCount:
    total: int
```

Yield the exact total when the result iterator returns IDs for only one page.

### `render_search_fragment`

[`from django_abx_search.stream import render_search_fragment`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L182)

```python
def render_search_fragment(
    request, url, *, phase, cursor, generation, allowed_paths, header_prefix="X-Search-", page_token=None, refresh_user=False
): ...
```

Use `allowed_paths` to restrict which local views can run. An unlisted path or a response without a
renderable page returns `None`.

### `external_search_stream_response`

[`from django_abx_search.stream import external_search_stream_response`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L239)

```python
def external_search_stream_response(
    iter_external_results,
    *,
    render_fragment,
    progress=None,
    thread_name="search",
    header_prefix="X-Search-",
    generation=None,
    error_message="Could not load search results",
): ...
```

Return this response from a Django view to show results that come from an external service and have no local IDs.

The worker calls `iter_external_results(stop_event=...)`. Your `render_fragment` function receives
batches as `external` and returns HTML for the browser. These records stay out of the cached
selection.

### `search_stream_response`

[`from django_abx_search.stream import search_stream_response`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L293)

```python
def search_stream_response(
    iter_search_result_ids,
    *,
    cache_key,
    render_fragment=None,
    progress: SearchProgress | None = None,
    page_size=100,
    requested_sort=False,
    using="default",
    cache_alias="default",
    thread_name="search",
    header_prefix="X-Search-",
    generation=None,
    page_token=None,
    preview_only=False,
    batch_progress=None,
    trace=None,
    on_close=None,
    extra_results=None,
): ...
```

Return [`search_stream_response`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py) from a Django view served over ASGI. Pass an iterator that yields matching IDs and checks the cancellation event when the browser disconnects.

- **Live rows** · Pass `render_fragment` and `progress=SearchProgress()` to send HTML and counts together.
  Yield `SearchPreview(pk)` while sorting or `SearchCount(total)` when the total is already known.
- **Progress** · [`SearchProgress`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/progress.py) reports the current step, provider and number of records checked.
- **Remote records** · Use [`external_search_stream_response`](#external_search_stream_response) for a remote catalog or `extra_results` to
  append related rows separately from the local selection.
- **Bulk actions** · Use a cache key specific to the user, query, sort order and filters.
  `search_state(request, key)` returns matching IDs and completion flags for 60 seconds after each update.
  Check current access and completion before acting on all matches.

### `search_row_cursor`

[`from django_abx_search.stream import search_row_cursor`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L517)

```python
def search_row_cursor(rows, previous): ...
```

Pass the last cursor as `previous`, or an empty string for a new page. A changed row order can
require replacing all the rows.
Validate against current, permission-filtered rows. A new sort, removed
permission or changed prefix gets an authoritative replacement page.
A long-running disk scan can resume even after a server cache expires.

### `SearchProgress`

[`from django_abx_search.stream.progress import SearchProgress`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/progress.py#L7)

```python
class SearchProgress:
    def __init__(self): ...

    @contextmanager
    def phase(self, name, provider="", *, timeout=None, idle_since=None, started=None): ...

    def reading(self, iterable, name, provider="", *, timeout=None, per_read=False, idle_since=None): ...

    def sql(self, execute, sql, params, many, context): ...

    def sample(self): ...
```

Create one instance per search and pass it to [`search_stream_response`](#search_stream_response) to show what the search is doing.

Your worker can name a step with `with progress.phase("matching"):` and update `checked` and `total`
as it examines records. The stream reads these values and reports changes to the browser.

### `RankedIds`

[`from django_abx_search.stream.queryset import RankedIds`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/queryset.py#L16)

```python
class RankedIds(Protocol):
    def __call__(self, *, limit: int, stop_event: Event) -> Iterator: ...
```

Yield primary keys in rank order up to `limit`. Stop reading when the consumer sets `stop_event`.

### `iter_search_matches`

[`from django_abx_search.stream.queryset import iter_search_matches`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/queryset.py#L22)

```python
def iter_search_matches(
    stop_event: Event,
    *,
    page_size: int,
    page_query: QuerySet | None = None,
    ranked_query: QuerySet | None = None,
    requested_sort: bool = False,
    fragments: bool = False,
    search: ProviderSearch | None = None,
    result_ids: Callable[[], Iterator] | None = None,
    ranked_ids: RankedIds | None = None,
    normalize: Callable[[Any], Any] | None = None,
    progress: SearchProgress | None = None,
) -> Iterator: ...
```

Stream provider IDs or a SQL page with one lookahead row. An explicit sort takes precedence over ranking.

### `search_field`

[`from django_abx_search.templatetags.search_field import search_field`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/templatetags/search_field.py#L9)

```python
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
): ...
```

Add editable filters and autocomplete to a Django search form. In `author:"Jane Austen"`,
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
  `aliases={"by": "author"}` to [`parse()`](#parse) so `by:"Jane Austen"` works like `author:"Jane Austen"`.
- **Suggestions** · Use `choices` for a fixed list. For live results, pass a URL as `suggestions`.
  Typing `title:Adve` sends `operator=title&prefix=Adve`. Return a JSON object such as
  `{"values": ["The Adventures of Tom Sawyer"]}` using only records the current user can see.
- **Values** · Pass `list_fields` to suggest each value in `language:en,fr`. Include fields in
  `free_suggestions` to offer the text as typed, or in `literal_fields` to quote the chosen value.
- **Comparisons** · Use `lookups` and `examples` to suggest searches such as `title__icontains:world`.
- **Multiple forms** · Give each field a distinct `field_id` and accessible `label`. Set `name` to
  change the query parameter and `scope_label` to show which collection the search covers.

[View and suggestion endpoint](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py) · [Search template](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/books.html)

![Autocomplete offers three matching titles as the reader types title:Adve on a phone](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/input/titles.png)
