"""Exercise the search stream and the browser's row selection over real ASGI requests."""

import json
import os
import socket
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest
import requests
import uvicorn
from django.conf import settings
from django.contrib.staticfiles.handlers import ASGIStaticFilesHandler
from django.core.asgi import get_asgi_application
from django.http import JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import path
from django.views.generic import TemplateView
from playwright.sync_api import expect, sync_playwright

from django_abx_search.stream import IncompleteSearch, SearchProgress, external_search_stream_response, search_state, search_stream_response


def books(request):
    return render(request, "stream.html")


def stream(request):
    from catalog.models import Book
    from django.db.models import Q

    term = request.GET["q"]
    scope = Book.objects.filter(Q(title__icontains=term) | Q(author__icontains=term)).order_by("title")
    progress = SearchProgress() if "rows" in request.GET else None

    def matches(stop_event):
        # A book can match both the prefix and substring queries.
        # Its first position must survive both waves.
        for wave in (scope.filter(Q(title__istartswith=term) | Q(author__istartswith=term)), scope):
            for pk in wave.values_list("pk", flat=True).iterator(chunk_size=1):
                if stop_event.is_set():
                    return
                yield pk
            if "prefix_only" in request.GET:
                raise IncompleteSearch

    def render_fragment(phase, cursor, ids=(), *, done=False, indexed_match=None, external=()):
        if external or isinstance(cursor, int):
            return {"html": render_to_string("rows.html", {"rows": external}), "headers": {"Offset": cursor}}
        # Reapply visibility before rendering even when the worker had
        # already checked the original queryset.
        records = scope.in_bulk(ids)
        rows = [records[pk] for pk in ids if pk in records]
        template = "change_list.html" if request.GET.get("rows") == "table" else "rows.html"
        return {"html": render_to_string(template, {"rows": rows}), "headers": {}}

    if request.GET.get("rows") == "external":

        def books(stop_event):
            return scope.iterator()

        return external_search_stream_response(
            books, render_fragment=render_fragment, progress=progress if "progress" in request.GET else None
        )

    def other_books():
        return list(Book.objects.filter(author__in=scope.values("author")).exclude(pk__in=scope))

    return search_stream_response(
        matches,
        cache_key=request.GET.urlencode(),
        progress=progress,
        render_fragment=render_fragment if progress else None,
        extra_results=other_books if request.GET.get("rows") == "related" else None,
    )


def state(request):
    return JsonResponse(search_state(request, request.GET.urlencode()), safe=False)


urlpatterns = [
    path("", books),
    path("books/", TemplateView.as_view(template_name="change_list.html")),
    path("search/", stream),
    path("state/", state),
]


pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.urls(__name__)]


@pytest.fixture(autouse=True)
def seed_books():
    from catalog.models import load_books

    load_books()


@pytest.fixture
def server():
    host = "127.0.0.1"
    # Bind before starting the server to avoid a port-selection race.
    with socket.socket() as listener:
        listener.bind((host, 0))
        listener.listen()
        app = uvicorn.Server(uvicorn.Config(ASGIStaticFilesHandler(get_asgi_application()), lifespan="off"))
        thread = threading.Thread(target=app.run, kwargs={"sockets": [listener]})
        thread.start()
        try:
            yield f"http://{host}:{listener.getsockname()[1]}/"
        finally:
            app.should_exit = True
            thread.join()


def test_public_search_stream_populates_public_results_cache(server):
    from catalog.models import Book

    url = server + "search/?q=Adventures"
    response = requests.get(url, timeout=10)
    assert response.status_code == 200
    assert response.headers["X-Accel-Buffering"] == "no"
    counts = list(map(int, response.content.split()))
    assert counts[:2] == [0, 1] and counts[-1] == 3
    generation = response.headers["X-Search-Generation"]
    state_url = server + "state/?q=Adventures"
    result = requests.get(state_url, timeout=10).json()
    ids = list(Book.objects.filter(title__icontains="Adventures").order_by("title").values_list("pk", flat=True))
    assert result == {"ids": ids, "done": True, "partial": False}
    assert requests.get(url, timeout=10).headers["X-Search-Generation"] != generation
    assert requests.get(state_url, headers={"X-Search-Generation": generation}, timeout=10).json() == result
    assert requests.get(state_url, headers={"X-Search-Generation": "invalid"}, timeout=10).json() is None


def test_streamed_match_is_reconciled_with_the_scoped_page(server):
    response = requests.get(server + "search/?q=Doyle&rows", timeout=10)
    assert response.status_code == 200
    lines = response.content.splitlines()
    fragments = [json.loads(line.split(b" ", 1)[1]) for line in lines if line.startswith((b"first ", b"rows "))]
    assert "The Adventures of Sherlock Holmes" in fragments[0]["html"] and "The Lost World" not in fragments[0]["html"]
    assert all("Tom Sawyer" not in fragment["html"] for fragment in fragments)
    assert fragments[0]["count"] == 1 and not fragments[0]["done"]
    assert fragments[-1]["count"] == 4 and fragments[-1]["done"]
    assert fragments[-1]["html"].count("data-result-id") == 4
    assert lines.index(b'work {"phase":"preview"}') < next(i for i, line in enumerate(lines) if line.startswith(b"first "))
    assert not any(b'"phase":"planning"' in line for line in lines[lines.index(b'work {"phase":"preview"}') :])
    assert b'work {"phase":"rendering"}' in lines


def test_external_search(server):
    query = "?q=Doyle&rows=external"
    response = requests.get(server + "search/" + query, timeout=10)
    assert response.status_code == 200 and response.headers["X-Accel-Buffering"] == "no"
    assert response.headers["Cache-Control"] == "private, no-store" and response.headers["X-Search-Generation"]
    start, *lines = response.content.splitlines()
    assert start.strip() == b"0"
    fragments = [json.loads(line.removeprefix(b"rows ")) for line in lines]
    assert fragments[0]["count"] == 1 and not fragments[0]["done"]
    assert "The Adventures of Sherlock Holmes" in fragments[0]["html"]
    count = 0
    for fragment in fragments:
        assert fragment["headers"]["Offset"] == count
        count += fragment["html"].count("data-result-id")
        assert fragment["count"] == count
    assert count == 4 and fragments[-1]["done"]
    tracked = requests.get(server + "search/" + query + "&progress", timeout=10).content.splitlines()
    assert tracked[1] == b'work {"phase":"external"}'
    assert tracked[-2] == b'work {"phase":"rendering"}'
    assert json.loads(tracked[-1].removeprefix(b"rows "))["count"] == count
    assert requests.get(server + "state/" + query, timeout=10).json() is None


def test_extra_results_do_not_change_selection(server):
    query = "?q=Sherlock&rows=related"
    response = requests.get(server + "search/" + query, timeout=10)
    assert response.status_code == 200
    final = json.loads(response.content.splitlines()[-1].removeprefix(b"rows "))
    assert final["count"] == 1 and final["done"]
    assert "The Lost World" in final["html"] and "Sherlock Holmes" not in final["html"]
    assert requests.get(server + "state/" + query, timeout=10).json() == {"ids": [1661], "done": True, "partial": False}


def test_partial_search(server):
    response = requests.get(server + "search/?q=H.+G.&prefix_only", timeout=10)
    assert response.status_code == 200
    result = requests.get(server + "state/?q=H.+G.&prefix_only", timeout=10).json()
    assert result["done"] and result["partial"] and len(result["ids"]) == 3


def test_search_waves_preserve_selection(server):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 650, "height": 500})
        assert page.goto(server).ok
        field = page.get_by_role("searchbox")
        output = page.get_by_role("status")
        field.fill("Adventures")
        field.press("Enter")
        expect(output).to_have_text("3 books")
        selected = page.get_by_role("checkbox", name="The Adventures of Sherlock Holmes")
        selected.check()
        # The selected row is also the first preview of the next query.
        # Its DOM node must survive both the preview and the final page.
        node = selected.element_handle()
        if directory := os.environ.get("SCREENSHOT_DIR"):
            page.locator("main").screenshot(path=Path(directory) / "adventures.png")
        field.fill("Doyle")
        # Keep a write transaction open until the browser receives progress.
        # The selected row should remain visible while the next read waits.
        with closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            field.press("Enter")
            expect(output.get_by_role("progressbar")).to_be_visible()
            expect(output.locator(".search-phase-time")).not_to_have_text("0s")
            expect(selected).to_be_checked()
            if directory:
                page.locator("main").screenshot(path=Path(directory) / "waiting.png")
        expect(output).to_have_text("4 books")
        expect(selected).to_be_checked()
        assert node.evaluate("(box) => box.isConnected && box.checked")
        expect(page.locator("input:checked")).to_have_count(1)
        expect(page.get_by_text("Tom Sawyer")).to_have_count(0)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.locator("html").evaluate("root => root.scrollWidth <= root.clientWidth")
        if directory:
            page.locator("main").screenshot(path=Path(directory) / "doyle.png")
        field.fill("no matches")
        field.press("Enter")
        expect(output).to_have_text("0 books")
        expect(page.get_by_role("checkbox")).to_have_count(0)
        browser.close()


def test_public_search_stream_preserves_search_form_dom(server):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 650, "height": 480})
        assert page.goto(server + "books/").ok
        search = page.get_by_role("searchbox")
        field = search.element_handle()
        search.fill("Austen")
        search.press("Enter")
        expect(page.get_by_role("row")).to_have_count(5)
        expect(page.locator(".public-count")).to_have_text("4 books")
        expect(page.get_by_text("Pride and Prejudice")).to_be_visible()
        if directory := os.getenv("SCREENSHOT_DIR"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            page.locator("main").screenshot(path=Path(directory) / "change_list.png")
        search.fill("misérables")
        search.press("Enter")
        expect(page.get_by_role("row")).to_have_count(3)
        expect(page.locator(".public-count")).to_have_text("2 books")
        expect(page.get_by_text("Pride and Prejudice")).to_have_count(0)
        assert field.evaluate("input => input.isConnected && input === document.activeElement")
        browser.close()


def test_sqlite_stream_cancellation(server):
    from django.core.signals import request_finished

    finished = threading.Event()

    def released(**kwargs):
        finished.set()

    # Hold a real exclusive SQLite lock across the first read. Work updates
    # must still reach the browser before the query produces a single row.
    query = "?q=Dickens&rows"
    with closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        request_finished.connect(released)
        with requests.get(server + "search/" + query, stream=True, timeout=10) as response:
            assert response.status_code == 200
            stream = response.iter_lines()
            assert next(stream).strip() == b"0"
            work = (json.loads(line[5:]) for line in stream if line.startswith(b"work "))
            sample = next(sample for sample in work if sample["phase"] != "planning")
            # Django 6.1 reads the DB during connection setup. On 5.2 the
            # first read happens inside the SQL execution wrapper.
            assert sample["phase"] in {"matching", "sql"} and sample["checked"] == 0
            (worker,) = [thread for thread in threading.enumerate() if thread.name == "search"]
        # Allow ASGI to process the disconnect before releasing the read.
        # Otherwise the database can win the race and finish normally.
        assert finished.wait(5)
        request_finished.disconnect(released)
    worker.join(timeout=5)
    assert not worker.is_alive()
    # A disconnected request cannot publish a complete search generation.
    result = requests.get(server + "state/" + query, timeout=10).json()
    assert not result["done"]


def test_search_row_cursor():
    from catalog.models import Book

    from django_abx_search.stream import search_row_cursor

    books = list(Book.objects.order_by("title")[:3])
    retained, cursor = search_row_cursor(books[:2], "start")
    assert retained == 0
    assert search_row_cursor(books, cursor)[0] == 2
    assert search_row_cursor(books[1:], cursor)[0] == 0


def test_search_membership_and_page_keys(rf, django_user_model):
    from django.http import QueryDict

    from django_abx_search.stream import search_cache_key, sql_page_key

    request = rf.get("/books/")
    request.user = django_user_model.objects.create_user(username="librarian")

    def key(query, viewer=request.user.pk):
        return search_cache_key("/books/", QueryDict(query), prefix="books:", scope={"user": viewer}, exclude=("p", "o"))

    membership = key("author=Austen&language=en&language=fr")
    assert membership == key("language=en&language=fr&author=Austen&o=title&p=2")
    assert membership != key("author=Austen&language=fr&language=en")
    assert membership != key("author=Austen&language=en&language=fr", viewer=None)

    page = sql_page_key(request, "/books/?author=Austen&o=title", "first", prefix="page:")
    assert page == sql_page_key(request, "/books/?o=title&author=Austen", "first", prefix="page:")
    assert page != sql_page_key(request, "/books/?author=Austen&o=-title", "first", prefix="page:")
    assert page != sql_page_key(request, "/books/?author=Austen&o=title", "next", prefix="page:")


def test_streamed_page_lookahead_and_count():
    from catalog.models import Book

    from django_abx_search.stream import SearchCount
    from django_abx_search.stream.queryset import iter_search_matches

    stop = threading.Event()
    books = Book.objects.filter(author="Jane Austen").order_by("title")
    assert list(iter_search_matches(stop, page_query=books, page_size=2)) == [158, 105, 1342]
    assert list(iter_search_matches(stop, ranked_query=books, page_size=2, requested_sort=True)) == [158, 105, 1342, SearchCount(4)]
    assert list(iter_search_matches(stop, ranked_query=books, page_size=2, fragments=True)) == [158, 105, 1342]
    results = iter_search_matches(stop, page_query=books, page_size=2)
    assert next(results) == 158
    stop.set()
    assert list(results) == []
