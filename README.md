# django-abx-search

[![Tests](https://github.com/ArchiveBox/django-abx-search/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-abx-search/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-306998?logo=python&logoColor=white)

🔎 **Search Django records with expressions like** `author:"Arthur Conan Doyle" language:en`. Let people combine filters, see matches as they arrive and act on selected rows across pages.

![A book search with author and language filters](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/input/results.png)

| What you need | Where to start |
|---|---|
| Suggest fields and values as someone types | [Search input](#search_field) |
| Translate a query with `AND`, `OR` and exclusions into database filters | [Parser](#parse) and [SQLSearch](#sqlsearch) |
| Keep a search index’s ranking while checking which records the user can see | [Search backends](#filter_search_ids) |
| Show the first page while the database counts the rest | [Pagination](#acceleratedpaginator) |
| Update results in place and keep rows checked | [Streaming](#search_stream_response) and [browser controls](#readsearchstream) |
| Add filters, totals and grouped actions to Django admin | [Optional change list](#change_list_template) |

```mermaid
flowchart LR
    A[Search field] --> B[Parsed query]
    B --> C[Django queryset]
    B --> D[Search index]
    D -->|Ranked IDs| C
    C --> E[Page of records]
    C --> F[Stream of matches]
```

1. **Install**

   ```sh
   uv add git+https://github.com/ArchiveBox/django-abx-search.git
   ```

2. **Form and page templates** · `settings.py`

   ```python
   INSTALLED_APPS += ["django_abx_search"]
   ```

   ```django
   {% load search_field %}
   <form method="get">
     {% search_field query operators=operators %}
     <button>Search</button>
   </form>
   ```

   ![Keyboard suggestions for title, author and language](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/input/suggestions.png)

3. **Database search** · `views.py`

   ```python
   from django_abx_search.language import parse, substring
   from django_abx_search.language.search import SQLSearch


   def search_books(books, query):
       fields = {"author", "title", "language"}
       tree = parse(query, operators=fields)

       def condition(term):
           field = term.field if term.field in fields else "title"
           return substring(field, term)

       return SQLSearch(books, tree, condition).sql_queryset()
   ```

   Pass a queryset limited to records the current user can read. A provider can supply matching IDs, and Django checks them against that same queryset.

   ![A search index returns four IDs, of which three match the author](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/backends/ranked.png)

   [Stream results into a page](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/test_stream.py) · [Keep selections while searching](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/stream.html) · [Page through matches](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/urls.py)

   ![A checked book remains visible as a second search begins](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/stream/waiting.png)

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

   ![Django admin with two pages selected and a grouped access menu](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/actions.png)

   [Action groups](#action_buttonshtml) · [Selection across pages](#selection_menuhtml) · [Mobile controls](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/change_list/mobile.png)

[Django query expressions](https://docs.djangoproject.com/en/5.2/ref/models/expressions/) · [Django admin filters](https://docs.djangoproject.com/en/5.2/ref/contrib/admin/filters/) · [django-filter](https://pypi.org/project/django-filter/) · [Haystack](https://github.com/django-haystack/django-haystack) · [Smart folders](https://github.com/ArchiveBox/django-smart-folders) · [Rules engine](https://github.com/ArchiveBox/django-rules-engine)

## API Reference

[`search_field`](#search_field) · [`field:value`](#fieldvalue) · [`search_content_ids`](#search_content_ids) · [`django_abx_search/pagination.html`](#django_abx_searchpaginationhtml) · [`readSearchStream`](#readsearchstream) · [`syncSearchRows`](#syncsearchrows) · [`changelistSearch`](#changelistsearch) · [`change_list_template`](#change_list_template) · [`change_list_panel.html`](#change_list_panelhtml) · [`search_form.html`](#search_formhtml) · [`filters.html`](#filtershtml) · [`actions.html`](#actionshtml) · [`action_buttons.html`](#action_buttonshtml) · [`action_summary.html`](#action_summaryhtml) · [`selection_menu.html`](#selection_menuhtml) · [`get_backend`](#get_backend) · [`iter_backend_content_ids`](#iter_backend_content_ids) · [`iter_query_search_ids`](#iter_query_search_ids) · [`ranked_page_ids`](#ranked_page_ids) · [`iter_filtered_search_result_ids`](#iter_filtered_search_result_ids) · [`filter_search_ids`](#filter_search_ids) · [`prioritize_metadata_matches`](#prioritize_metadata_matches) · [`parse`](#parse) · [`leaves`](#leaves) · [`simplify`](#simplify) · [`substring`](#substring) · [`sql_bounds`](#sql_bounds) · [`external_query`](#external_query) · [`SQLSearch`](#sqlsearch) · [`PagedQuerySet`](#pagedqueryset) · [`queryset_page_count`](#queryset_page_count) · [`AcceleratedPaginator`](#acceleratedpaginator) · [`queryset_page`](#queryset_page) · [`iter_ranked_ids`](#iter_ranked_ids) · [`QuerySetSearch`](#querysetsearch) · [`IncompleteSearch`](#incompletesearch) · [`search_state`](#search_state) · [`external_search_stream_response`](#external_search_stream_response) · [`search_stream_response`](#search_stream_response) · [`SearchProgress`](#searchprogress)

### `search_field`

Use `{% load search_field %}` and `{% search_field query operators=operators %}` in a search form.
The [template tag](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/templatetags/search_field.py) fills
[field.html](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/templates/django_abx_search/field.html) with
the initial query and each operator’s `key` and optional `choices`. Editing a badge updates the
plain text submitted under `name` (default `q`). The `scope_label` stays visible beside the query.

For live suggestions, set `suggestions` to your view’s URL. The [browser](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/static/django_abx_search/field.js)
sends GET parameters `operator` and `prefix`. Return a JSON object with a `values` list restricted
to choices the current user may see.

### `field:value`

The [parser](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py) accepts a field name followed by a word or
quoted phrase. In `author:"Jane Austen" (title:Pride OR title:Emma) ~status:draft`, spaces mean
`AND`, parentheses group alternatives and `~` excludes drafts. Supply `author`, `title` and
`status` in `operators` when parsing this query.

### `search_content_ids`

To add a [search provider](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/providers.py), register an instance by its lowercase `name`.
Set `enabled_key` to the configuration key that turns the provider on and `config.search_scan`
to indicate whether it scans every record.

When selected, the provider receives `search_content_ids(query, *, environ, timeout, stop_event)`.
Return an iterator of primary keys with a `close()` method. Check the timeout in seconds and stop
reading when the supplied cancellation event is set.

### `django_abx_search/pagination.html`

Include the [navigation template](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/templates/django_abx_search/pagination.html)
after a list. Pass `page_obj` and the links returned by `AcceleratedPaginator.page_links()` as
`page_links`. Your view supplies `previous_page_url` and `next_page_url` when those pages exist.

Extend the template to replace the `controls` or `summary` blocks. The `classes` and `attributes`
blocks customize the navigation element.

### `readSearchStream`

`readSearchStream(response, progress, renderResults, updateCount)`

Load [the browser script](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/static/django_abx_search/search_stream.js) and create
`searchProgress(pageSize)` for each search. Pass the response from `fetch()` to `readSearchStream`.
It updates the count as results arrive and waits for your `renderResults(fragment, count, done)`
callback to finish before passing it the next group of rows.

### `syncSearchRows`

`syncSearchRows(current, incoming, retained=0, idKey='resultId')`

In the callback, pass the current results container and the new rows from `searchFragment(await fragment.text())`.
The browser matches rows by `data-result-id` so a checked row stays selected as its position changes.
[See the complete form and callback](https://github.com/ArchiveBox/django-abx-search/blob/main/tests/templates/stream.html).

### `changelistSearch`

`changelistSearch(options)`

Call once when the search form and results are on the page. Supply `fetchSearch` to request results
from your view and `pageSize` for progress reporting. The returned function runs a search for a form.

A new search replaces the query in the address bar and cancels the previous request. As results arrive,
the browser updates rows, counts and pagination. Set `readOnly: true` for a list without admin actions
or `infiniteScroll: true` to load subsequent pages on scroll.

### `change_list_template`

Register `django_abx_search.change_list` in `INSTALLED_APPS` to enable these templates. Set this attribute on a `ModelAdmin` to [`django_abx_search/change_list/change_list.html`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/change_list.html).

Django builds the table from the current queryset, search term, filters and ordering on each request.
The browser remembers whether the filter panel is collapsed. Selecting rows changes which records
Django sends to the chosen action.

Extend the template to add controls in `changelist_tools` or replace `change_list_panel`.

### `change_list_panel.html`

Use the [panel](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/change_list_panel.html)
with Django’s current change list in `cl`. Override `before_form` or `after_form` to put content
outside the action form. Override `result_list` to change how matching records appear or `filters`
to replace the filter panel.

### `search_form.html`

The [search toolbar](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/search_form.html)
displays `cl.query` and the current result count. Use `toolbar_tools` for extra controls,
`search_input` for a custom input or `search_count` to change the count display.

### `filters.html`

The [filter panel](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/filters.html)
renders the filters Django builds for this request. Choosing a filter changes the query string.
The browser stores the panel’s open or closed state separately.

### `actions.html`

The [action toolbar](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/change_list/templates/django_abx_search/change_list/actions.html)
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

### `get_backend`

[`from django_abx_search.backends import get_backend`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L38)

Call once per search to select a provider from the mapping of names to backends.

The enabled provider named by `SEARCH_BACKEND_ENGINE` takes priority, followed by registration
order. Scans are excluded when an indexed provider is enabled or the configured provider is missing.
Returns `None` if no provider qualifies.

`get_backend(backends, config)`

### `iter_backend_content_ids`

[`from django_abx_search.backends import iter_backend_content_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L50)

Pass the selected backend and search text to get an iterator of matching record IDs. A provider that
cannot run this query returns no iterator (`None`).

The backend receives your environment and timeout in seconds. For a single word,
`paginate_words=True` and a cancellation event also support providers that implement
`search_word_pages`.

```python
iter_backend_content_ids(
    backend, query, *, environ, timeout, stop_event=None,
    paginate_words=False, progress=None, backend_name=None,
)
```

### `iter_query_search_ids`

[`from django_abx_search.backends import iter_query_search_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L103)

Wrap a provider’s result iterator to keep only distinct IDs in discovery order. The wrapper closes the
source when exhausted, closed or stopped at `max_results`.

`iter_query_search_ids(ids, *, max_results=None)`

### `ranked_page_ids`

[`from django_abx_search.backends import ranked_page_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L153)

Use this in a list view to display ranked search results. It checks IDs against the user’s `scope`
queryset and returns up to `size` primary keys after skipping `start` visible matches.

`ranked_page_ids(scope, ids, *, start, size, normalize=None)`

### `iter_filtered_search_result_ids`

[`from django_abx_search.backends import iter_filtered_search_result_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L173)

Use this before displaying a stream of results from an external index. It checks the IDs against a
queryset the user may see and yields each visible ID once in provider order.

```python
iter_filtered_search_result_ids(
    iterator, queryset, *, normalize=None, batch_size=512,
    flush_max_delay=0.05,
)
```

### `filter_search_ids`

[`from django_abx_search.backends import filter_search_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L240)

Restrict a queryset to the IDs returned by a search provider.

Pass the records the current user may see as `scope`. With `ranked=True`, call
`.order_by("search_rank")` on the result to keep the provider’s order. Django
checks the scope when it reads the rows, so a deleted or hidden record drops
out without changing other records’ ranks.

![Three books by Jane Austen in the order returned by the search provider](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/backends/ranked.png)

`filter_search_ids(scope, ids, *, ranked=False)`

### `prioritize_metadata_matches`

[`from django_abx_search.backends import prioritize_metadata_matches`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/backends/__init__.py#L264)

Combine matches from metadata and full-text search within one queryset.

Pass `ordering` to sort metadata matches first, then use those fields to break ties.
This reads up to 501 IDs from each search immediately. For large result sets Django
uses subqueries and applies the requested ordering without a rank.

```python
prioritize_metadata_matches(
    base_queryset, metadata_queryset, fulltext_queryset, *, ordering=None,
)
```

### `parse`

[`from django_abx_search.language import parse`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L65)

Call from a search view to turn text into a single `Term` or a tree of `Expr` groups. Invalid input raises `ValueError`.

A term has a `field` and `value`. Each group combines its `args` with `and`, `or` or `not`. Supply
field names in `operators`. Check Django lookup paths separately before using them in a database
filter. An unquoted leading `^` or trailing `$` selects `startswith` or `endswith`, and both
together select `exact`. Pass a term to [`substring()`](#substring) or iterate `term.operands()` for a list.

```python
parse(
    source, *, django=False, operators=(), aliases=None, list_fields=(),
    text_field=None,
)
```

### `leaves`

[`from django_abx_search.language import leaves`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L197)

Walk a parsed query when your view needs to resolve each condition separately. The iterator yields
terms in input order, including excluded terms.

`leaves(node)`

### `simplify`

[`from django_abx_search.language import simplify`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L210)

After checking some conditions, pass their terms and boolean results as a mapping. The result is a
smaller query or a boolean if the answer is already known.

`simplify(node, values)`

### `substring`

[`from django_abx_search.language import substring`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L288)

Use in `queryset.filter()` to find literal text anywhere in a field. It returns a Django `Q`
condition. Pass a parsed `Term` to honor anchors, or a string for literal text. Unanchored
text with uppercase letters matches case sensitively unless you set `match_case`.

`substring(field, value, *, match_case=None)`

### `sql_bounds`

[`from django_abx_search.language import sql_bounds`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L344)

Use before a slow external search to identify records the database can already confirm or rule out.

Map terms to Django `Q` conditions in `sql`. Omit terms still waiting for results. The returned pair
describes certain matches and possible matches. Either filter may be a boolean when all or no
records qualify.

`sql_bounds(node, sql, text=None, *, db=None, max_cost=None, cost=None, group=None)`

### `external_query`

[`from django_abx_search.language import external_query`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/__init__.py#L430)

Split a user's search into a provider name, a set of sources, and the remaining search text.

Pass a mapping of provider names to field names. For `{"library": "branch"}`, the query
`branch:central author:Austen` selects `library`, sources `{"central"}`, and `author:Austen`.
A query without a selector keeps its original text. Ambiguous selections raise `ValueError`
before any provider is contacted.

`external_query(query, providers)`

### `SQLSearch`

[`from django_abx_search.language.search import SQLSearch`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/language/search.py#L18)

Run a parsed query against records a user may see.

Create one instance per search. Pass a queryset, the result of [`parse()`](#parse), and a function that
returns a Django `Q` condition for each allowed term. Return `None` for terms an external index
must check. The search keeps the conditions and caches the database plan on this instance.

With `count_field="author"`, `author_count__gt:1` selects books whose author has multiple
matching books. The count uses distinct records within the filtered queryset before pagination.

![Finding books by H. G. Wells and streaming their IDs in title order](https://raw.githubusercontent.com/ArchiveBox/django-abx-search/main/docs/images/language/sql.png)

```python
SQLSearch(
    scope, tree, predicate, *, count_field=None, group=None, stop_event=None,
    streaming=False, progress=None, reader_limit=None,
)
```

#### `SQLSearch.sql_queryset`

Return a lazy queryset for the whole expression, or `None` if some terms still need external results.

Set `ranked=True` to let a subclass’s `ranked_fields` and `priority_orderings` prioritize
indexed matches. For a ranked search that needs a preview, the first call returns `None`.
Use `settled=True` for the ordered queryset when serving later pages.

`sql_queryset(*, ranked=False, settled=False)`

#### `SQLSearch.stream_queryset`

Pass the queryset from [`sql_queryset()`](#sqlsearchsql_queryset) to read primary keys as the database finds them.
Explicit ordering takes precedence over early index matches. Set the search’s `stop_event`
to cancel further reads.

`stream_queryset(matches)`

#### `SQLSearch.confirm_postings`

Pass a page of primary keys from a search index and the `Term` they match as `word`.
This records the term for each eligible ID and yields IDs that satisfy the full expression
within the original queryset. Later pages can confirm additional terms for the same ID.

`confirm_postings(ids, word=None)`

### `PagedQuerySet`

[`from django_abx_search.pagination.models import PagedQuerySet`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/models.py#L5)

Use `objects = PagedQuerySet.as_manager()` on a model when a batch job needs to read and update many records.

Call `paged_iterator()` on a filtered queryset. It reads 500 records at a time by default and closes
each read before yielding the records. Use a unique, non-null ordering such as `pk` to resume from
the last row. Your job decides which records to update.

### `queryset_page_count`

[`from django_abx_search.pagination.paginators import queryset_page_count`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L54)

Call from a list view when displaying a total is optional. Return the matching row count or `None` if the query times out.

`queryset_page_count(queryset, *, milliseconds=200)`

### `AcceleratedPaginator`

[`from django_abx_search.pagination.paginators import AcceleratedPaginator`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L66)

Create one paginator per list request with an ordered queryset and a page size.

Call `get_page()` with the requested number, then `page_links(page.number, page_url)` for links that
fit the screen. Your `page_url` function turns page numbers into URLs. The paginator caches the
total on first use.

### `queryset_page`

[`from django_abx_search.pagination.paginators import queryset_page`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/paginators.py#L138)

Fetch a page of filtered results when you need to offer a Next link without counting every match.

Pass the filtered queryset and its base queryset with the same output fields. Use a zero-based
`start` and ask for one more than the page size. An extra row means another page exists.

`queryset_page(queryset, *, base_queryset, start, size, count=None)`

### `iter_ranked_ids`

[`from django_abx_search.pagination.prefetch import iter_ranked_ids`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/prefetch.py#L317)

Use this when some matches should appear before others, such as exact titles before partial titles.

Pass `waves` as a list of queryset and filter pairs in priority order. The iterator yields primary
keys once, sorting each group by `ordering` and stopping at `limit` if supplied.

`iter_ranked_ids(waves, ordering, *, limit=None, stop_event=None, parallel=False)`

### `QuerySetSearch`

[`from django_abx_search.pagination.search import QuerySetSearch`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/pagination/search.py#L17)

Create one search per request with the queryset the user may see.

Call `stream_sql(condition)` with a Django `Q` filter to read matching primary keys as the database
finds them. The iterator tracks which IDs it has yielded to avoid duplicates. Set the supplied
`stop_event` to cancel the search.

```python
QuerySetSearch(
    scope, *, stop_event=None, streaming=False, progress=None,
    reader_limit=None,
)
```

### `IncompleteSearch`

[`from django_abx_search.stream import IncompleteSearch`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L25)

Raise this from your result iterator when it stops before checking all records. The stream marks the
cached IDs as partial so later requests can avoid treating them as a complete selection.

### `search_state`

[`from django_abx_search.stream import search_state`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L31)

Call from a later request to read the matching IDs and the `done` and `partial` flags saved by [`search_stream_response`](#search_stream_response).

Use the same cache key. The request header selects a specific run, otherwise the latest run is used.
Missing or expired results return `None`. Check the user’s access again before acting on the IDs.

```python
search_state(
    request, key, *, cache_alias='default',
    generation_header='X-Search-Generation',
)
```

### `external_search_stream_response`

[`from django_abx_search.stream import external_search_stream_response`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L219)

Return this response from a Django view to show results that come from an external service and have no local IDs.

The worker calls `iter_external_results(stop_event=...)`. Your `render_fragment` function receives
batches as `external` and returns HTML for the browser. These records stay out of the cached
selection.

```python
external_search_stream_response(
    iter_external_results, *, render_fragment, progress=None,
    thread_name='search', header_prefix='X-Search-', generation=None,
    error_message='Could not load search results',
)
```

### `search_stream_response`

[`from django_abx_search.stream import search_stream_response`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/__init__.py#L267)

Return this response from a Django view to send matching counts and optional HTML rows to the browser as a search runs.

A worker calls your iterator with a cancellation event and collects the IDs it yields. The stream
sets that event on disconnect and caches IDs and completion flags for 60 seconds after each update.
Use a separate `cache_key` for each user, query and filter combination.

```python
search_stream_response(
    iter_search_result_ids, *, cache_key, render_fragment=None, progress=None,
    page_size=100, requested_sort=False, using='default',
    cache_alias='default', thread_name='search', header_prefix='X-Search-',
    generation=None, page_token=None, preview_only=False, batch_progress=None,
    trace=None, on_close=None, extra_results=None,
)
```

### `SearchProgress`

[`from django_abx_search.stream.progress import SearchProgress`](https://github.com/ArchiveBox/django-abx-search/blob/main/django_abx_search/stream/progress.py#L7)

Create one instance per search and pass it to [`search_stream_response`](#search_stream_response) to show what the search is doing.

Your worker can name a step with `with progress.phase("matching"):` and update `checked` and `total`
as it examines records. The stream reads these values and reports changes to the browser.

`SearchProgress()`
