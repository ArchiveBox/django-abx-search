import json
import re

import pytest
from catalog.models import Book, load_books
from django.contrib.auth.models import Group

from django_abx_search.language import Expr, Term, has_uppercase, leaves, literal_pattern, parse, simplify, substring


def test_anchors_apply_to_unquoted_edges_of_each_operand():
    options = {"operators": {"title", "tags"}, "list_fields": {"tags"}}
    term = parse('tags:^"web,notes"$,research$,^annual-"reports-","^income$"', **options)
    assert term.items == ("web,notes", "research", "annual-reports-", "^income$")
    assert term.lookups == ("exact", "endswith", "startswith", "")
    assert parse('title:"How to make $"', **options) == Term("title", "How to make $")
    assert parse("title:a^b$c", **options) == Term("title", "a^b$c")
    assert parse("title__regex:^Django$") == Term("title__regex", "^Django$")
    assert parse('title__icontains=^"Django templates"$').lookups == ("exact",)
    assert parse('title:^"Django templates"$', django=True).lookups == ("exact",)
    assert parse("title:^Django", **options) != parse("title:Django$", **options)


@pytest.mark.django_db
def test_anchored_book_filters():
    from django.db import connection
    from django.db.models.lookups import Exact

    load_books()
    for query, lookup, expected in (
        ('title:^"The Adventures"', "startswith", {74, 1661}),
        ("title:^THE", "startswith", set()),
        ("title:WORLD$", "endswith", set()),
        ('title:"World"$', "endswith", {139}),
        ('title:^"The Lost World"$', "exact", {139}),
        ('title:^"The Lost"$', "exact", set()),
        ('title:^"The .ost World"$', "exact", set()),
    ):
        term = parse(query, operators={"title"})
        predicate = substring("title", term)
        if connection.vendor == "sqlite" and lookup != "exact":
            comparison, verification = predicate.children
            assert comparison == (f"title__{lookup}", term.value)
            assert isinstance(verification, Exact)
        else:
            assert predicate.children == [(f"title__{lookup}", term.value)]
        assert set(Book.objects.filter(predicate).values_list("pk", flat=True)) == expected


def test_operator_membership():
    options = {"operators": {"tags", "title"}, "list_fields": {"tags"}, "aliases": {"tag": "tags"}}
    assert parse('"ABC:DEF"') == Term("literal", "ABC:DEF")
    assert parse('tags:"ABC:DEF"', **options) == Term("tags", "ABC:DEF")
    assert parse(r'tags:"a,b","say \"yes\""', **options) == Term("tags", 'a,b,say "yes"', ("a,b", 'say "yes"'))
    with pytest.raises(ValueError, match="Invalid quoted text"):
        parse('title:"unfinished', **options)

    tree = parse('tag:"ABC:DEF" tags:abc,"green choice"', **options)
    assert tree == Expr("and", (Term("tags", "ABC:DEF"), Term("tags", "abc,green choice")))
    tree = parse('title:missing OR tags:abc title:"ABC:DEF"', **options)
    missing, tag, title = leaves(tree)
    assert tree == Expr("or", (missing, Expr("and", (tag, title))))
    assert simplify(tree, {missing: False, tag: True}) == title
    assert simplify(tree, {missing: False, tag: False}) is False
    assert simplify(parse('title:"abc:def" AND ~title:weekly', **options), {Term("title", "abc:def"): True}) == Expr(
        "not", (Term("title", "weekly"),)
    )


def test_quoted_and_unquoted_link_values_match_the_same_substring():
    page = "https://news.ycombinator.com/newest"
    assert parse(page) == Term("word", page)
    for operand in (page, json.dumps(page)):
        assert parse(f"linkedto:{operand}", operators={"linksto"}, aliases={"linkedto": "linksto"}) == Term("linksto", page)


def test_quoted_and_unquoted_text():
    assert parse("deep:observatory", text_field="deep") == parse("observatory")
    assert parse('deep:"observatory station"', text_field="deep") == parse('"observatory station"')
    assert literal_pattern("abc:def").search("Solar ABC:DEF report")
    assert not literal_pattern("Abc:Def").search("Solar ABC:DEF report")


def test_django_lookups():
    assert parse('tags__name__exact:"web,notes"') == Term("tags__name__exact", "web,notes")
    assert parse("codename__exact=view_user") == Term("codename__exact", "view_user")
    assert parse("config__PERMISSIONS__exact:public", django=True) == Term("config__PERMISSIONS__exact", "public")
    assert parse('tag:"ABC:DEF"', django=True, aliases={"tag": "tags"}) == Term("tag", "ABC:DEF")


@pytest.mark.parametrize(
    "query",
    [
        "",
        "name:",
        "name:user OR",
        "(name:user",
        "unknown:user",
        '""',
        r'"\u0000"',
        r'"\ud800"',
        "name:user,",
        "name:" + ",".join(["user"] * 101),
        "u" * 4097,
        "user " * 129,
    ],
)
def test_invalid_query(query):
    with pytest.raises(ValueError):
        parse(query, operators={"name"}, list_fields={"name"})


@pytest.mark.django_db
def test_native_substrings_preserve_literal_unicode_and_punctuation():
    names = ["a%_b", "aXXb", "Key", "Key", "key", "ſtudy", "İstanbul", "café", "CAFÉ"]
    for name in names:
        Group.objects.create(name=name)
    for text in ("%_", "key", "Key", "study", "istanbul", "café", "CAFÉ"):
        # The original regex lookup is the reference for this database's
        # Unicode folding (PostgreSQL uses its configured collation).
        reference = Group.objects.filter(**{"name__regex" if has_uppercase(text) else "name__iregex": re.escape(text)})
        assert set(Group.objects.filter(substring("name", text)).values_list("name", flat=True)) == set(
            reference.values_list("name", flat=True)
        )


@pytest.mark.django_db
def test_book_search():
    load_books()
    query = parse('author:"Jane Austen" AND title:pride', operators={"title", "author"})
    author, title = leaves(query)
    books = Book.objects.filter(substring(author.field, author.value))
    assert list(books.order_by("title").values_list("title", flat=True)) == [
        "Emma",
        "Persuasion",
        "Pride and Prejudice",
        "Sense and Sensibility",
    ]
    assert simplify(query, {author: True}) == title
    assert books.get(substring(title.field, title.value)).title == "Pride and Prejudice"


@pytest.mark.django_db
def test_negated_sql_bounds():
    from catalog.models import Book, load_books
    from django.db.models import Q

    from django_abx_search.language import positive_terms, sql_bounds

    load_books()
    tree = parse("author:Austen AND ~title:Emma", operators={"author", "title"})
    author, title = leaves(tree)
    assert list(positive_terms(tree)) == [author]
    books = Book.objects.order_by("pk")
    conditions = {author: Q(author="Jane Austen")}
    lower, upper = sql_bounds(tree, conditions)
    assert lower is False
    assert list(books.filter(upper).values_list("pk", flat=True)) == [105, 158, 161, 1342]
    conditions[title] = Q(title="Emma")
    lower, upper = sql_bounds(tree, conditions)
    assert lower == upper
    assert list(books.filter(lower).values_list("pk", flat=True)) == [105, 161, 1342]


@pytest.mark.django_db
def test_author_count_before_paging():
    from django_abx_search.language.search import SQLSearch

    load_books()
    scope = Book.objects.exclude(title="Emma").order_by("pk")
    tree = parse("(author:Austen OR author:Wells) author_count__gt:2 author_count__lte:3", operators={"author"})
    search = SQLSearch(scope, tree, lambda term: substring("author", term.value), count_field="author")
    assert list(search.sql_queryset().values_list("pk", flat=True)[:2]) == [35, 36]
    assert list(search.stream_queryset(search.sql_queryset())) == [35, 36, 105, 159, 161, 1342]

    negative = SQLSearch(scope, parse("~author_count__gte:3"), lambda term: substring("author", term.value), count_field="author")
    assert set(negative.sql_queryset().values_list("author", flat=True)) == {"Lewis Carroll", "Mark Twain", "Bram Stoker", "Victor Hugo"}
    for source in ("author_count__gte:-1", "author_count__in:2", "author:Austen OR author_count__gt:1"):
        with pytest.raises(ValueError, match="author_count"):
            SQLSearch(scope, parse(source, operators={"author"}), lambda term: substring("author", term.value), count_field="author")


def test_external_operator():
    from django_abx_search.language import external_query

    providers = {"archive": "peer"}
    query = 'title:^"Space exploration"$ tags:"funding$",^lunar'
    assert external_query("peer:archive.org " + query, providers) == ("archive", {"archive.org"}, query)
    assert external_query('peer:"archive.org" "NASA science"', providers) == ("archive", {"archive.org"}, '"NASA science"')
    for text in ("nasa.gov peer:arquivo.pt peer:ARCHIVE.ORG", "(peer:arquivo.pt OR peer:archive.org) AND nasa.gov"):
        assert external_query(text, providers) == ("archive", {"archive.org", "arquivo.pt"}, "nasa.gov")
    for text in ('"peer:archive.org"', "https://archive.org/peer:archive.org", "nasa.gov"):
        assert external_query(text, providers) == (None, set(), text)
    for text in ("~peer:archive.org", "peer:archive.org OR nasa.gov", "peer:", 'peer:"archive.org'):
        with pytest.raises(ValueError):
            external_query(text, providers)


@pytest.mark.django_db
def test_index_matches_require_both_terms_within_scope():
    from django_abx_search.language.search import SQLSearch

    load_books()
    scope = Book.objects.exclude(title="Emma")
    query = parse("Jane Austen")
    first, last = leaves(query)
    search = SQLSearch(scope, query, lambda term: None)
    assert search.sql_queryset() is None
    assert list(search.confirm_postings([105, 158, 161], first)) == []
    assert list(search.confirm_postings([161, 158, 105, 1342], last)) == [161, 105]
    assert list(search.confirm_postings([1342], first)) == [1342]


@pytest.mark.django_db
def test_stream_respects_explicit_order_and_cancellation():
    from threading import Event

    from django_abx_search.language.search import SQLSearch

    load_books()
    stop = Event()
    tree = parse("author:Wells OR author:Austen", operators={"author"})
    search = SQLSearch(Book.objects.order_by("-pk"), tree, lambda term: substring("author", term.value), streaming=True, stop_event=stop)
    rows = search.stream_queryset(search.sql_queryset())
    assert next(rows) == 1342
    stop.set()
    assert list(rows) == []


@pytest.mark.django_db
def test_config_search_matches_nested_values_not_keys():
    from django.db.models.functions import JSONObject

    from django_abx_search.language import ConfigContains

    load_books()
    books = Book.objects.annotate(metadata=JSONObject(edition=JSONObject(author="author", title="title")))
    assert list(books.filter(ConfigContains("metadata", "persuasion")).values_list("pk", flat=True)) == [105]
    assert not books.filter(ConfigContains("metadata", "edition")).exists()
    assert not books.filter(ConfigContains("metadata", "PERSUASION")).exists()
    assert set(
        books.filter(ConfigContains("metadata", parse('author:^"Jane Austen"$', operators={"author"}))).values_list("pk", flat=True)
    ) == {105, 158, 161, 1342}


@pytest.mark.django_db
def test_provider_candidates_keep_scope_boolean_filters_and_order():
    from providers import backends

    from django_abx_search.language.execution import ProviderSearch
    from django_abx_search.stream import SearchProgress

    class TitleSearch(ProviderSearch):
        backend = backends["word"]
        candidate_fields = ("pk", "title")

        def provider(self, backend, terms, rows):
            for pk, book in rows.items():
                positions = {term: book.title.casefold().find(term.value.casefold()) for term in terms}
                yield (
                    pk,
                    {term: pos >= 0 for term, pos in positions.items()},
                    {term: 1 / (1 + pos) for term, pos in positions.items() if pos >= 0},
                )

    load_books()
    scope = Book.objects.exclude(pk=11)
    tree = parse("adventures OR (author:Doyle AND ~hound)", operators={"author"})

    def predicate(term):
        if term.field == "author":
            return substring("author", term)

    progress = SearchProgress()
    search = TitleSearch(scope, tree, predicate, progress=progress)
    assert list(search.stream()) == [74, 1661, 139, 2097]
    assert progress.checked == progress.total == scope.count()
    assert not search.partial
    ordered = TitleSearch(scope.order_by("-pk"), tree, predicate).queryset()
    assert list(ordered.values_list("pk", flat=True)) == [2097, 1661, 139, 74]
    assert not ordered.search_partial


@pytest.mark.django_db(transaction=True)
def test_provider_index_and_sql_share_scope_and_deduplicate():
    from django.db import connection
    from providers import Title

    from django_abx_search.language.execution import ProviderSearch

    class TitleIndex(Title):
        def search_word_pages(self, query, *, environ, timeout):
            # A provider runs in an index reader thread, outside Django's
            # request cleanup. Release its own connection on that same thread.
            try:
                ids = list(self.search_content_ids(query.title(), environ=environ, timeout=timeout, stop_event=None))
            finally:
                connection.close()
            yield ids

    class BookSearch(ProviderSearch):
        backend = TitleIndex()

        def provider(self, backend, terms, rows):
            for pk, book in rows.items():
                yield pk, {t: t.value.title() == book.title for t in terms}, {}

    load_books()
    tree = parse("dracula OR emma OR persuasion OR title:emma", operators={"title"})
    search = BookSearch(Book.objects.exclude(pk=105), tree, lambda t: substring("title", t) if t.field == "title" else None, streaming=True)
    search.evidence = {term: substring("author", term) for term in search.terms if term.field == "word"}
    assert sorted(search.stream()) == [158, 345]
    # The index can confirm a match but cannot establish that it has every title.
    assert search.partial
