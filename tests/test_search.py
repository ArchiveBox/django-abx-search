from contextlib import ExitStack
from threading import Event

import pytest
from catalog.models import Book, load_books
from django.db import transaction
from django.db.models import Q

from django_abx_search.pagination.search import QuerySetSearch

pytestmark = pytest.mark.django_db(transaction=True)


def test_independent_sql_conjuncts_preserve_membership_and_order():
    load_books()
    books = Book.objects.exclude(pk=158)
    search = QuerySetSearch(books)
    austen = Q(author="Jane Austen")
    french = Q(language="fr")
    title = Q(title__icontains="e")
    for predicate in (
        austen & title,
        (austen & title) | (french & ~title),
        ~((austen | french) & title),
        title | french | title,
        austen & ~austen,
    ):
        ids = list(search.stream_sql(predicate))
        assert len(ids) == len(set(ids))
        assert set(ids) == set(books.filter(predicate).values_list("pk", flat=True))
    assert {pk for pk in search.indexed_witnesses(austen | Q(pk__in=[105, 158, 11]))} == {105, 161, 1342, 11}
    assert dict(search.candidate_rows([105, 158, 11], austen, title)) == {105: True, 11: False}
    assert dict(search.candidate_rows([105, 158, 11], austen, austen)) == {105: True}
    assert not list(search.candidate_rows([105, 158, 11], False, False))
    assert list(search.ranked_rows(books, austen, [Q(pk=161), Q(pk=1342)])) == [161, 1342, 105]
    ordered = books.order_by("language")
    assert [row.pk for _, page in search.candidate_pages(ordered) for row in page] == list(
        books.order_by("language", "pk").values_list("pk", flat=True)
    )


def test_index_results_and_other_sql_matches_share_scope():
    load_books()
    books = Book.objects.exclude(pk=161)
    search = QuerySetSearch(books)
    author = Q(author="Jane Austen")
    title = Q(title__icontains="world")
    ready = Event()
    with ExitStack() as stack:
        readers = search.prefetch_matches(
            stack, ready, author | title, cheap=author, possible=True, candidate_scope=search.candidate_scope(True)
        )
        ids = [pk for page in search.sql_pages(readers, ready=ready) for pk in page]
        assert sorted(ids) == [36, 105, 139, 158, 1342]
        assert not readers


def test_uncommitted_rows_and_cancellation():
    stop = Event()
    search = QuerySetSearch(Book.objects.all(), stop_event=stop)
    with transaction.atomic():
        load_books()
        assert set(search.stream_sql(Q(pk=11) | Q(pk=35))) == {11, 35}
    results = search.stream_sql(Q(language="en") | Q(language="fr"))
    assert next(results)
    stop.set()
    results.close()
    assert not list(search.stream_sql(Q(language="en")))


def test_conjunction_must_match_the_same_related_row():
    from django.contrib.contenttypes.models import ContentType

    scope = ContentType.objects.all()
    add = Q(permission__codename__startswith="add_")
    delete = Q(permission__codename__startswith="delete_")
    assert scope.filter(add).exists() and scope.filter(delete).exists()
    assert not scope.filter(add & delete).exists()
    assert list(QuerySetSearch(scope).stream_sql(add & delete)) == []
