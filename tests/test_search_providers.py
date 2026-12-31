from inspect import GEN_CLOSED, getgeneratorstate
from sys import stdout
from threading import Event

import pytest
from catalog.models import Book, load_books
from django.core.serializers.base import ProgressBar
from providers import backends

from django_abx_search.backends import get_available_backends, get_backend, iter_backend_content_ids, iter_query_search_ids


def test_scan_is_only_available_without_a_configured_index():
    for engine, author, title, expected in (
        ("author", True, False, "author"),
        ("word", True, False, "author"),
        ("exact_title", False, True, "exact_title"),
        ("word", False, True, "exact_title"),
        ("author", False, False, "word"),
        ("word", False, False, "word"),
        (" EXACT-TITLE ", True, True, "exact_title"),
        ("", True, True, "author"),
    ):
        config = {"SEARCH_BACKEND_ENGINE": engine, "AUTHOR_ENABLED": author, "TITLE_ENABLED": title, "WORD_ENABLED": True}
        assert get_backend(backends, config).name == expected
        assert ("author" in get_available_backends(backends, config)) == author
        assert ("exact_title" in get_available_backends(backends, config)) == title
        assert ("word" in get_available_backends(backends, config)) == (expected == "word")

    disabled = {"SEARCH_BACKEND_ENGINE": "word", "AUTHOR_ENABLED": False, "TITLE_ENABLED": False, "WORD_ENABLED": False}
    assert get_backend(backends, disabled) is None
    assert get_available_backends(backends, disabled) == {}
    missing = dict(disabled, SEARCH_BACKEND_ENGINE="removed", WORD_ENABLED=True)
    assert get_backend(backends, missing) is None
    assert "word" not in get_available_backends(backends, missing)


@pytest.mark.django_db
def test_search_content_ids():
    load_books()
    book = Book.objects.get(title="Persuasion")
    selected = get_backend(backends, {"SEARCH_BACKEND_ENGINE": "exact-title"})
    ids = iter_backend_content_ids(selected, "Persuasion", environ={}, timeout=5)
    assert list(iter_query_search_ids(ids)) == [book.pk]
    assert getgeneratorstate(ids) == GEN_CLOSED
    selected = get_backend(backends, {})
    ids = iter_backend_content_ids(selected, "Jane Austen", environ={}, timeout=5)
    assert list(iter_query_search_ids(ids, max_results=2)) == list(
        Book.objects.filter(author=book.author).order_by("title").values_list("pk", flat=True)[:2]
    )
    assert getgeneratorstate(ids) == GEN_CLOSED


@pytest.mark.django_db
def test_duplicate_hits_do_not_consume_limit():
    load_books()
    # A title can match both a prefix and a broader search.
    titles = Book.objects.values_list("pk", flat=True)
    prefix = titles.filter(title__startswith="The Lost")
    ids = prefix.union(titles.filter(title__icontains="world", author__in=["H. G. Wells", "Arthur Conan Doyle"]), all=True).order_by("-pk")
    assert list(ids) == [139, 139, 36]
    assert list(iter_query_search_ids(ids.iterator(), max_results=2)) == [139, 36]


@pytest.mark.django_db
def test_word_pages():
    load_books()
    selected = get_backend(backends, {"AUTHOR_ENABLED": False, "TITLE_ENABLED": False})
    stop = Event()
    options = {"environ": {}, "stop_event": stop, "paginate_words": True}
    assert iter_backend_content_ids(selected, "Lost World", timeout=5, **options) is None
    expected = list(Book.objects.filter(title__icontains="the").order_by("title").values_list("pk", flat=True))
    assert len(expected) == 8
    ids = iter_backend_content_ids(selected, "the", timeout=5, **options)
    assert list(iter_query_search_ids(ids)) == expected
    # Reporting progress doesn't require first-result timing support.
    ids = iter_backend_content_ids(selected, "the", timeout=5, progress=ProgressBar(stdout, len(expected)), **options)
    assert list(iter_query_search_ids(ids)) == expected
    with pytest.raises(TimeoutError):
        next(iter_backend_content_ids(selected, "the", timeout=0, **options))
    ids = iter_backend_content_ids(selected, "the", timeout=5, **options)
    assert [next(ids), next(ids)] == expected[:2]
    stop.set()
    assert list(ids) == []


@pytest.mark.django_db
def test_scoped_results():
    from django_abx_search.backends import iter_filtered_search_result_ids, ranked_page_ids

    load_books()
    scope = Book.objects.filter(author="Jane Austen")
    matches = Book.objects.order_by("-pk").values_list("pk", flat=True)
    ids = list(scope.order_by("-pk").values_list("pk", flat=True))
    assert list(iter_filtered_search_result_ids([*matches, *matches], scope, batch_size=2)) == ids
    assert ranked_page_ids(scope, map(str, matches), start=1, size=2, normalize=str) == ids[1:3]


@pytest.mark.django_db(transaction=True)
def test_prefetch_pages():
    from django_abx_search.backends import prefetch_pages

    load_books()
    backend = backends["word"]
    ready = Event()
    with prefetch_pages(backend.search_word_pages("Adventures", environ={}, timeout=5), ready) as pages:
        ids = []
        for page in pages:
            if not page:
                assert ready.wait(5)
                ready.clear()
            ids.extend(page)
    assert set(ids) == set(Book.objects.filter(title__icontains="Adventures").values_list("pk", flat=True))


@pytest.mark.django_db
def test_filter_search_ids_rechecks_visibility_in_provider_order():
    from django_abx_search.backends import filter_search_ids

    load_books()
    scope = Book.objects.filter(author="Jane Austen")
    ranked = filter_search_ids(scope, [161, 11, 105, 158], ranked=True)
    Book.objects.filter(pk=105).delete()
    assert list(ranked.order_by("search_rank").values_list("pk", flat=True)) == [161, 158]
    assert list(ranked.order_by("title").values_list("pk", flat=True)) == [158, 161]


@pytest.mark.django_db
def test_prioritize_metadata_matches():
    from django_abx_search.backends import prioritize_metadata_matches

    load_books()
    scope = Book.objects.filter(language="en")
    author = Book.objects.filter(author="Arthur Conan Doyle")
    titles = Book.objects.filter(title__icontains="World")
    matches = prioritize_metadata_matches(scope, author, titles, ordering=["pk"])
    assert list(matches.values_list("pk", "search_rank")) == [(139, 0), (1661, 0), (2097, 0), (2852, 0), (36, 1)]


@pytest.mark.django_db
def test_large_uuid_search_keeps_ranks_after_deletion():
    from uuid import uuid4

    from catalog.models import BookCopy

    from django_abx_search.backends import filter_search_ids

    load_books()
    copies = BookCopy.objects.bulk_create([BookCopy(id=uuid4(), book_id=1342) for _ in range(520)])
    scope = BookCopy.objects.filter(book__author="Jane Austen")
    ranked = filter_search_ids(scope, [str(copy.pk) for copy in copies], ranked=True)
    BookCopy.objects.filter(pk=copies[0].pk).delete()
    assert list(ranked.order_by("search_rank").values_list("pk", flat=True)) == [copy.pk for copy in copies[1:]]
    assert filter_search_ids(scope, [copy.pk for copy in copies]).count() == 519


def test_normalize_uuid():
    from uuid import uuid4

    from django_abx_search.backends import normalize_uuid

    key = uuid4()
    assert normalize_uuid(key) == normalize_uuid(f" {str(key).upper()} ") == key.hex
    assert normalize_uuid(str(key)[:-1]) is None
    assert normalize_uuid("g" + key.hex[1:]) is None
