import os
from pathlib import Path
from secrets import token_urlsafe

import pytest
from django.contrib.flatpages.models import FlatPage
from django.contrib.sites.models import Site
from playwright.sync_api import expect, sync_playwright


@pytest.fixture
def pages(db):
    # Public documentation titles and URL paths keep the screenshots repeatable
    # without network access. MDN also matches "form" so a dropped site filter is visible.
    django, _ = Site.objects.update_or_create(pk=1, defaults={"domain": "docs.djangoproject.com", "name": "Django"})
    python = Site.objects.create(domain="docs.python.org", name="Python")
    mdn = Site.objects.create(domain="developer.mozilla.org", name="MDN")
    for site, prefix, titles in (
        (
            django,
            "/en/5.2/",
            {
                "topics/forms/": "Working with forms",
                "topics/forms/modelforms/": "Creating forms from models",
                "topics/forms/formsets/": "Formsets",
                "ref/forms/fields/": "Form fields",
                "topics/db/models/": "Models",
                "topics/db/queries/": "Making queries",
                "topics/db/transactions/": "Database transactions",
                "topics/db/aggregation/": "Aggregation",
                "topics/cache/": "Django’s cache framework",
                "topics/email/": "Sending email",
                "topics/templates/": "Templates",
                "topics/security/": "Security in Django",
            },
        ),
        (
            python,
            "/3/tutorial/",
            {
                "controlflow.html": "More Control Flow Tools",
                "datastructures.html": "Data Structures",
                "classes.html": "Classes",
                "errors.html": "Errors and Exceptions",
                "modules.html": "Modules",
                "venv.html": "Virtual Environments and Packages",
            },
        ),
        (
            mdn,
            "/en-US/docs/Web/HTML/Reference/Elements/",
            {key: f"<{key}> HTML {key} element" for key in ("form", "input", "label", "select", "button", "textarea")},
        ),
    ):
        for path, title in titles.items():
            FlatPage.objects.create(url=prefix + path, title=title).sites.add(site)


def test_change_list(live_server, admin_user, pages):
    password = token_urlsafe()
    admin_user.set_password(password)
    admin_user.save()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1080, "height": 510})
        assert page.goto(f"{live_server.url}/admin/flatpages/flatpage/").ok
        page.get_by_label("Username:").fill(admin_user.username)
        page.get_by_label("Password:").fill(password)
        page.get_by_role("button", name="Log in").click()
        filters = page.locator("#changelist-filter")
        toggle = page.locator("#changelist-toolbar-filter-toggle")
        expect(page.locator(".action-summary")).to_have_attribute("data-summary-ready", "1")
        assert page.evaluate("counts => counts.map(window.djangoAdminChangeList.compactCount)", [value for value, _ in MOBILE_COUNTS]) == [
            label for _, label in MOBILE_COUNTS
        ]
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(filters).to_be_hidden()
        buttons = page.locator(".action-buttons")
        expect(buttons).to_be_hidden()
        page.locator("#action-toggle").check()
        expect(buttons).to_be_visible()
        access = page.get_by_role("combobox", name="Access")
        expect(access).to_have_count(1)
        expect(access.locator("option")).to_have_text(["", "Require login", "Allow public access"])
        page.locator(".question a").click()
        expect(page.locator("input.select-across")).to_have_value("1")
        expect(page.locator(".action-selected-current")).to_have_text("24")
        assert page.locator(".action-buttons").bounding_box()["y"] >= page.locator("#toolbar").bounding_box()["y"] + 40
        if output := os.environ.get("SCREENSHOT_DIR"):
            directory = Path(output)
            directory.mkdir(parents=True, exist_ok=True)
            page.mouse.move(0, 0)
            page.screenshot(path=directory / "select_across.png", full_page=True)
        page.locator(".clear a").click()
        expect(page.locator("input.select-across")).to_have_value("0")
        expect(buttons).to_be_hidden()
        page.locator(".action-page-select").click()
        expect(page.locator(".action-selected-current")).to_have_text("8")
        if output:
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator(".action-count-toggle").click()
            expect(page.locator(".action-menu")).to_be_visible()
            page.mouse.move(0, 0)
            page.screenshot(path=directory / "mobile.png")
            page.keyboard.press("Escape")
            page.set_viewport_size({"width": 1080, "height": 510})
        expect(page.locator("input.select-across")).to_have_value("0")
        page.locator("#action-toggle").uncheck()
        expect(page.locator(".action-selected-current")).to_have_text("0")
        toggle.click()
        expect(filters).to_be_visible()
        filters.get_by_text("Show counts").click()
        filters.get_by_text("docs.djangoproject.com (12)").click()
        search = page.locator("#searchbar")
        search.fill("form")
        search.press("Enter")
        expect(filters).to_be_visible()
        assert abs(page.locator("#toolbar").bounding_box()["y"] - page.locator(".action-summary").bounding_box()["y"]) < 10
        expect(page.locator("#result_list tbody tr")).to_have_count(4)
        expect(page.locator("#toolbar")).to_contain_text("4 results")
        expect(filters).to_contain_text("docs.djangoproject.com (4)")
        if output:
            page.mouse.move(0, 0)
            page.screenshot(path=directory / "filters.png", full_page=True)
        filters.get_by_role("button", name="Hide").click()
        page.reload()
        expect(filters).to_be_hidden()
        checkboxes = page.locator("#result_list tbody input.action-select")
        checkboxes.first.check()
        checkboxes.last.check()
        expect(page.locator(".action-counter")).to_contain_text("2 of 4 selected")
        if output:
            page.mouse.move(0, 0)
            page.screenshot(path=directory / "actions.png", full_page=True)
        page.get_by_role("button", name="Delete selected flat pages").click()
        expect(page.locator("#content")).to_contain_text("Are you sure")
        page.locator('input[type="submit"]').click()
        expect(page.locator(".success")).to_contain_text("Successfully deleted 2 flat pages")
        expect(page.locator("#result_list tbody tr")).to_have_count(2)
        page.set_viewport_size({"width": 390, "height": 844})
        button = page.locator(".action-count-toggle")
        menu = page.locator(".action-menu")
        button.click()
        menu.locator('[data-selection="page"]').click()
        expect(checkboxes).to_have_count(2)
        expect(page.locator("input.action-select:checked")).to_have_count(2)
        button.click()
        expect(menu).to_be_visible()

        menu.locator('[data-selection="none"]').click()
        expect(page.locator("input.action-select:checked")).to_have_count(0)
        checkboxes.first.check()
        with page.expect_navigation():
            access.select_option("require_login")
        expect(page.locator("input.action-select:checked")).to_have_count(0)
        button.click()
        menu.locator('[data-selection="filters"]').click()
        expect(filters).to_be_visible()
        toggle.click()
        expect(filters).to_be_hidden()
        toggle.click()
        expect(filters).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()
    assert set(FlatPage.objects.filter(title__icontains="form").values_list("title", flat=True)) == {
        "Form fields",
        "Formsets",
        "<form> HTML form element",
    }
    assert FlatPage.objects.count() == 22
    assert FlatPage.objects.get(registration_required=True).title == "Form fields"


def test_other_models_keep_admin_templates(admin_client):
    response = admin_client.get("/admin/auth/group/")
    assert response.status_code == 200
    assert b"django_abx_search/change_list/" not in response.content
    assert b'id="changelist-search"' in response.content


MOBILE_COUNTS = [
    (0, "0"),
    (999, "999"),
    (1000, "1k"),
    (1001, "1.1k"),
    (9200, "9.2k"),
    (9999, "10k"),
    (10000, "10k"),
    (45598, "46k"),
    (240000, "240k"),
    (999000, "999k"),
    (999500, "1M"),
    (1000000, "1M"),
    (1050000, "1.1M"),
    (9800000, "9.8M"),
]


@pytest.mark.parametrize(("count", "label"), MOBILE_COUNTS)
def test_mobile_compact_count(count, label):
    from django_abx_search.change_list.templatetags.admin_change_list import compact_count

    assert compact_count(count) == label


def test_paged_change_list(admin_client):
    from catalog.models import Book, load_books
    from django.urls import reverse

    from django_abx_search.change_list.results import ResultRows, result_context

    load_books()
    url = reverse("admin:catalog_book_changelist")
    response = admin_client.get(url, {"p": 2, "all": 1})
    assert response.status_code == 200
    cl = response.context_data["cl"]
    assert cl.page_num == 2 and not cl.show_all
    assert cl.result_list == list(Book.objects.order_by("title")[4:8])
    assert not cl.result_count_exact and cl.display_result_count == 9
    assert cl.next_page_url == "?p=3" and cl.previous_page_url == "?p=1"
    assert b"9+</span>" in response.content
    assert b'class="sortoptions"' in response.content

    response = admin_client.get(url, {"q": "Austen", "all": 1})
    assert response.status_code == 200
    cl = response.context_data["cl"]
    assert cl.page_num == 1 and cl.show_all
    assert cl.result_count_exact and cl.display_result_count == 4
    assert cl.next_page_url is None and cl.previous_page_url is None
    assert b'aria-current="page">1</span>' in response.content
    assert b"Emma" in response.content
    table = ResultRows(cl.model_admin, cl.list_display, links=cl.list_display_links, url_for_result=cl.url_for_result)
    rows = table.render(cl.result_list)
    assert 'class="action-checkbox"' in rows[0][0]
    assert "Emma" in rows[0][1]
    assert "Jane Austen" in rows[0][2]
    assert cl.preserved_filters
    context = result_context(cl, rows, "")
    assert context["cl"] is cl
    assert cl.preserved_filters in rows[0][1]
    assert admin_client.get(url, {"p": 20}).status_code == 302


def test_search_rows_response(admin_client):
    from catalog.models import load_books
    from django.urls import reverse

    load_books()
    url = reverse("admin:catalog_book_changelist")
    preview = admin_client.get(url, headers={"X-Search-Rows": "0", "X-Search-Fragment": "preview"})
    assert preview.status_code == 200
    assert preview["X-Search-More-Rows"] == "1"
    first = preview.context_data["cl"].result_list
    assert len(first) == 1
    response = admin_client.get(url, headers={"X-Search-Rows": preview["X-Search-Rows"], "X-Search-Fragment": "rows"})
    assert response.status_code == 200
    assert response["X-Search-Retained"] == "1"
    assert response["X-Search-Page-Filled"] == "1"
    assert "X-Search-Generation" in response["Vary"]
    page = response.context_data["cl"].result_list
    assert len(page) == 4 and page[:1] == first
    assert response.context_data["additions"].result_list == page[1:]
    assert first[0].title.encode() not in response.content
    assert page[-1].title.encode() in response.content
    following = admin_client.get(url, {"p": 2}, headers={"X-Search-Fragment": "rows", "X-Search-Rows": "0"})
    assert following.status_code == 200
    assert following.context_data["cl"] is following.context_data["additions"]
    assert following["X-Search-Rows"] != response["X-Search-Rows"]
    assert all(book.title.encode() not in following.content for book in page)
