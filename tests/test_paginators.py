from os import environ
from pathlib import Path

import pytest
from catalog.models import load_books
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.db.models import Exists, OuterRef
from playwright.sync_api import expect, sync_playwright

from django_abx_search.pagination.models import PagedQuerySet
from django_abx_search.pagination.paginators import AcceleratedPaginator, iter_queryset_page, queryset_page, queryset_page_count


@pytest.mark.parametrize("order", [("pk",), ("name", "-pk"), ("name",)])
def test_paged_iterator(db, order):
    queryset = PagedQuerySet(model=Permission).filter(codename__contains="_").select_related("content_type").order_by(*order)
    rows = list(queryset.paged_iterator(chunk_size=3))
    assert len(rows) > 3
    assert rows == list(queryset)
    assert all("content_type" in row._state.fields_cache for row in rows)


def test_count_hint_and_budget(db, django_assert_num_queries):
    permissions = Permission.objects.order_by("pk")
    total = queryset_page_count(permissions)
    assert total == permissions.count()
    permissions.query._count_hint = total
    with django_assert_num_queries(0):
        assert AcceleratedPaginator(permissions, 3).count == total

    # The join has enough work to trigger SQLite's progress handler and
    # PostgreSQL's statement timeout. Verify cleanup on the same connection.
    table = Permission._meta.db_table
    query = f"SELECT COUNT(*) FROM {table} a, {table} b, {table} c, {table} d, {table} e, {table} f"
    slow = Permission.objects.extra(where=[f"({query}) > 0"])
    assert queryset_page_count(slow, milliseconds=1) is None
    assert queryset_page_count(permissions) == total


@pytest.mark.parametrize("related", [False, True])
def test_ordered_pages(db, related):
    base = Permission.objects.values_list("pk", flat=True)
    query = base.order_by("-pk").filter(codename__startswith="change_")
    if related:
        query = query.filter(Exists(ContentType.objects.filter(pk=OuterRef("content_type_id"), app_label="auth")))
    expected = list(query.all())
    assert len(expected) >= 3
    assert list(iter_queryset_page(query, base_queryset=base, start=0, size=2, chunk_size=1)) == expected[:2]
    assert queryset_page(query, base_queryset=base, start=2, size=2) == expected[2:4]
    assert list(query) == expected


def test_page_links(live_server):
    load_books()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 760, "height": 600})
        assert page.goto(live_server.url + "/pages/").ok
        expect(page.get_by_text("Page 1 of 10")).to_be_visible()
        page.get_by_role("link", name="Page 5", exact=True).click()
        expect(page.locator("[aria-current=page]")).to_have_text("5")
        expect(page.locator("article")).to_have_count(2)
        records = page.locator("article").all_text_contents()
        for width, name in ((760, "books"), (390, "compact")):
            page.set_viewport_size({"width": width, "height": 660})
            page.mouse.move(0, 0)
            expect(page.locator("nav [aria-hidden]:visible")).to_have_count(2 if width == 390 else 0)
            assert page.locator("article").all_text_contents() == records
            assert page.evaluate("document.body.scrollWidth") <= width
            assert page.locator("nav a:visible").evaluate_all("links => new Set(links.map(link => link.offsetTop)).size") == 1
            if output := environ.get("SCREENSHOT_DIR"):
                page.locator("main").screenshot(path=Path(output) / f"{name}.png")
        page.get_by_role("link", name="Next").click()
        expect(page.locator("[aria-current=page]")).to_have_text("6")
        assert set(page.locator("article").all_text_contents()).isdisjoint(records)
        page.get_by_role("link", name="Previous").click()
        assert page.locator("article").all_text_contents() == records
        page.get_by_role("link", name="Page 10", exact=True).click()
        expect(page.get_by_text("Page 10 of 10")).to_be_visible()
        expect(page.get_by_role("link", name="Next")).to_have_count(0)
        if output:
            page.mouse.move(0, 0)
            page.locator("main").screenshot(path=Path(output) / "last.png")
        page.set_viewport_size({"width": 760, "height": 600})
        page.get_by_role("searchbox").fill("Austen")
        page.get_by_role("button", name="Search").click()
        expect(page.get_by_text("Page 1 of 2")).to_be_visible()
        expect(page.locator("article span")).to_have_text(["Emma", "Persuasion"])
        page.get_by_role("link", name="Next").click()
        expect(page.get_by_role("searchbox")).to_have_value("Austen")
        expect(page.locator("article span")).to_have_text(["Pride and Prejudice", "Sense and Sensibility"])
        if output:
            page.mouse.move(0, 0)
            page.locator("main").screenshot(path=Path(output) / "search.png")
        browser.close()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("parallel", [True, False])
def test_ranked_ids(parallel):
    from catalog.models import Book
    from django.db.models import Q

    from django_abx_search.pagination.prefetch import indexed_predicate, iter_ranked_ids
    from django_abx_search.stream import SearchProgress

    load_books()
    scope = Book.objects.filter(language="en")
    exact = Q(author="Jane Austen")
    assert indexed_predicate(Book, exact)
    assert not indexed_predicate(Book, Q(author__icontains="Austen"))
    waves = [(scope, exact), (scope, Q(title__contains="e"))]
    assert list(iter_ranked_ids(waves, ["pk"], limit=6, parallel=parallel)) == [105, 158, 161, 1342, 11, 35]
    progress = SearchProgress()
    with progress.phase("sql"):
        ids = iter_ranked_ids(waves, ["pk"], limit=6, parallel=parallel, progress=progress)
        assert [progress.sample()[1]["passes"] for _ in ids] == [(0, 2)] * 4 + [(1, 2)] * 2
        # Stopping at a page boundary doesn't exhaust the last pass.
        assert progress.sample()[1]["passes"] == (1, 2)
        assert list(iter_ranked_ids(waves, ["pk"], parallel=parallel, progress=progress))
        assert progress.sample()[1]["passes"] == (2, 2)


@pytest.mark.parametrize("copies", [520, 1100])
def test_indexed_scope_page(db, copies):
    from uuid import uuid4

    from catalog.models import BookCopy
    from django.db import connection

    from django_abx_search.change_list.pagination import read_page_ids
    from django_abx_search.pagination.paginators import indexed_scope_page

    load_books()
    BookCopy.objects.bulk_create(BookCopy(id=uuid4(), book_id=1342 if n % 3 else 158) for n in range(copies))
    base = BookCopy.objects.values_list("pk", flat=True)
    choices = base.filter(book=1342).order_by("pk")
    for start in (0, 7, copies):
        expected = list(choices[start : start + 5])
        if connection.vendor == "sqlite":
            assert indexed_scope_page(choices, base, start, 5, row_count=base.count) == expected
        assert read_page_ids(choices, base, start, 5, row_count=base.count) == expected
        assert read_page_ids(choices, base, start, 5, sql_search=True) == expected
        assert read_page_ids(choices, base, start, 5, ranked_count=copies) == expected
