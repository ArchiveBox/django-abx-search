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


def screenshot(page, path, *labels):
    # Clip the README example to the toolbar and results. A caption strip over
    # the page heading keeps every label with its control without moving the UI.
    page.mouse.move(0, 0)
    controls = page.locator(
        "h1, #toolbar, #toolbar .query, .object-tools, .action-summary, .action-buttons, #changelist-filter, #result_list"
    )
    geometry = "elements => elements.map(el => el.getBoundingClientRect().toJSON())"
    before = controls.evaluate_all(geometry)
    notes = page.evaluate_handle(
        """labels => {
            const notes = document.body.appendChild(document.createElement('div'));
            notes.setAttribute('aria-hidden', 'true');
            const top = document.querySelector('#toolbar').getBoundingClientRect().top;
            notes.style.cssText = 'position:fixed;inset-inline:0;height:56px;background:white;z-index:9999;pointer-events:none';
            notes.style.top = (top - 56) + 'px';
            for (const [selector, label, arrow = '↓'] of labels) {
                const box = document.querySelector(selector).getBoundingClientRect();
                const note = notes.appendChild(document.createElement('span'));
                note.style.cssText = 'position:absolute;display:flex;align-items:center;' +
                    'gap:3px;white-space:nowrap;color:#a41349;font:bold 15px/1.1 sans-serif';
                note.textContent = label;
                const tip = note.appendChild(document.createElement('span'));
                tip.textContent = arrow;
                tip.style.font = 'bold 23px/1 sans-serif';
                if (arrow === '↓') {
                    note.style.flexDirection = 'column';
                    note.style.bottom = '0';
                    note.style.left = (box.left + box.width / 2 - note.offsetWidth / 2) + 'px';
                } else {
                    note.style.position = 'fixed';
                    if (arrow === '←') note.style.flexDirection = 'row-reverse';
                    note.style.left = (arrow === '←' ? box.right + 6 : box.left - note.offsetWidth - 6) + 'px';
                    note.style.top = (box.top + box.height / 2 - note.offsetHeight / 2) + 'px';
                }
            }
            return notes;
        }""",
        labels,
    )
    # The filter panel is height-limited by the viewport. Exclude unused space
    # below the list and keep the phone comparison focused on the controls.
    width = page.viewport_size["width"]
    if width == 390:
        height = page.locator("#result_list tbody tr").nth(2).evaluate("row => row.getBoundingClientRect().bottom")
    else:
        height = page.locator(".paginator, #changelist-filter:visible").evaluate_all(
            "elements => Math.max(...elements.map(el => el.getBoundingClientRect().bottom)) + 16",
        )
    top = notes.bounding_box()["y"]
    clip = {"x": 0, "y": top, "width": width, "height": height - top}
    assert controls.evaluate_all(geometry) == before
    page.screenshot(path=path, full_page=True, clip=clip)
    notes.evaluate("notes => notes.remove()")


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
        add = page.get_by_role("link", name="Add flat page", exact=True)
        expect(page.locator("#toolbar .object-tools")).to_be_visible()
        expect(add).to_have_count(1)
        assert add.evaluate("link => !link.closest('form')")
        assert abs(add.bounding_box()["y"] - toggle.bounding_box()["y"]) < 2
        assert page.evaluate("counts => counts.map(window.djangoAdminChangeList.compactCount)", [value for value, _ in MOBILE_COUNTS]) == [
            label for _, label in MOBILE_COUNTS
        ]
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(filters).to_be_hidden()
        buttons = page.locator(".action-buttons")
        delete = page.get_by_role("button", name="Delete selected flat pages")
        expect(add).to_be_visible()
        expect(delete).to_be_hidden()
        expect(buttons).to_be_hidden()
        if output := os.environ.get("SCREENSHOT_DIR"):
            directory = Path(output)
            directory.mkdir(parents=True, exist_ok=True)
            page.set_viewport_size({"width": 390, "height": 844})
            screenshot(page, directory / "mobile_toolbar.png", (".action-count-toggle", "Filters"), ("#toolbar .addlink", "Add"))
            page.set_viewport_size({"width": 1080, "height": 510})
        page.locator("#action-toggle").check()
        expect(buttons).to_be_visible()
        expect(add).to_be_hidden()
        expect(delete).to_be_visible()
        access = page.get_by_role("combobox", name="Access")
        expect(access).to_have_count(1)
        expect(access.locator("option")).to_have_text(["", "Require login", "Allow public access"])
        page.locator(".question a").click()
        expect(page.locator("input.select-across")).to_have_value("1")
        expect(page.locator(".action-selected-current")).to_have_text("24")
        expect(add).to_be_hidden()
        assert abs(buttons.bounding_box()["y"] - page.locator("#toolbar").bounding_box()["y"]) < 2
        if output:
            screenshot(page, directory / "select_across.png", (".action-summary", "All three pages"))
        page.locator(".clear a").click()
        expect(page.locator("input.select-across")).to_have_value("0")
        expect(buttons).to_be_hidden()
        page.locator(".action-page-select").click()
        expect(page.locator(".action-selected-current")).to_have_text("8")
        if output:
            page.set_viewport_size({"width": 390, "height": 844})
            page.locator(".action-count-toggle").click()
            expect(page.locator(".action-menu")).to_be_visible()
            screenshot(page, directory / "mobile.png", (".action-count-toggle", "Selected"))
            page.keyboard.press("Escape")
            page.set_viewport_size({"width": 1080, "height": 510})
        expect(page.locator("input.select-across")).to_have_value("0")
        page.locator("#action-toggle").uncheck()
        expect(page.locator(".action-selected-current")).to_have_text("0")
        toggle.click()
        expect(filters).to_be_visible()
        filters.get_by_text("Show counts").click()
        filters.get_by_text("docs.djangoproject.com (12)").click()
        search = page.locator("#toolbar .query")
        search.fill("form")
        search.press("Enter")
        expect(filters).to_be_visible()
        assert abs(page.locator("#toolbar").bounding_box()["y"] - page.locator(".action-summary").bounding_box()["y"]) < 10
        expect(page.locator("#result_list tbody tr")).to_have_count(4)
        expect(page.locator("#toolbar")).to_contain_text("4 results")
        expect(filters).to_contain_text("docs.djangoproject.com (4)")
        if output:
            page.set_viewport_size({"width": 1080, "height": 720})
            screenshot(
                page,
                directory / "filters.png",
                ("#toolbar .query", "Search within a site"),
                (".action-summary", "Matching pages"),
                ("#changelist-filter", "Filter by site"),
            )
            page.set_viewport_size({"width": 1080, "height": 510})
        filters.get_by_role("button", name="Hide").click()
        page.reload()
        expect(filters).to_be_hidden()
        if output:
            screenshot(
                page,
                directory / "toolbar.png",
                ("#changelist-toolbar-filter-toggle", "Site filters"),
                ("#toolbar .query", "Search by title or URL"),
                ("#toolbar .addlink", "Add a page"),
                (".action-summary", "Select rows"),
            )
        checkboxes = page.locator("#result_list tbody input.action-select")
        checkboxes.first.check()
        checkboxes.last.check()
        expect(page.locator(".action-counter")).to_contain_text("2 of 4 selected")
        assert page.locator("#toolbar").bounding_box()["height"] == 32
        for control in (delete, access):
            assert control.bounding_box()["height"] == 32
            assert abs(control.bounding_box()["y"] - page.locator("#toolbar").bounding_box()["y"]) < 2
        assert search.bounding_box()["width"] > 300
        if output:
            screenshot(
                page,
                directory / "actions.png",
                (".action-summary", "Selected"),
                ("[data-admin-action=delete_selected]", "Delete"),
                ("[data-action-menu]", "Access menu"),
            )
        page.get_by_role("button", name="Delete selected flat pages").click()
        expect(page.locator("#content")).to_contain_text("Are you sure")
        page.locator('input[type="submit"]').click()
        expect(page.locator(".success")).to_contain_text("Successfully deleted 2 flat pages")
        expect(page.locator("#result_list tbody tr")).to_have_count(2)
        page.set_viewport_size({"width": 390, "height": 844})
        button = page.locator(".action-count-toggle")
        menu = page.locator(".action-menu")
        expect(toggle).to_be_hidden()
        assert button.bounding_box()["x"] < search.bounding_box()["x"] < add.bounding_box()["x"]
        assert abs(button.bounding_box()["y"] - search.bounding_box()["y"]) < 2
        assert page.locator(".paginator").bounding_box()["y"] > checkboxes.last.bounding_box()["y"]
        button.click()
        menu.locator('[data-selection="page"]').click()
        expect(checkboxes).to_have_count(2)
        expect(page.locator("input.action-select:checked")).to_have_count(2)
        assert abs(button.bounding_box()["y"] - search.bounding_box()["y"]) < 2
        assert page.locator("#toolbar").bounding_box()["height"] == 36
        for control in (button, search, delete, access):
            assert control.bounding_box()["height"] == 28
            assert abs(control.bounding_box()["y"] - search.bounding_box()["y"]) < 2
        assert page.locator(".breadcrumbs").bounding_box()["height"] == 24
        assert page.locator(".breadcrumbs a").bounding_box()["height"] == 24
        title = page.locator(".breadcrumbs h1").bounding_box()
        assert title["x"] + title["width"] / 2 == pytest.approx(195, abs=1)
        button.click()
        expect(menu).to_be_visible()

        menu.locator('[data-selection="none"]').click()
        expect(page.locator("input.action-select:checked")).to_have_count(0)
        expect(add).to_be_visible()
        expect(delete).to_be_hidden()
        checkboxes.first.check()
        with page.expect_navigation():
            access.select_option("require_login")
        expect(page.locator("input.action-select:checked")).to_have_count(0)
        button.click()
        menu.locator('[data-selection="filters"]').click()
        expect(filters).to_be_visible()
        expect(toggle).to_be_hidden()
        page.locator("#changelist-filter-toggle").click()
        expect(filters).to_be_hidden()
        button.click()
        menu.locator('[data-selection="filters"]').click()
        expect(filters).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.set_viewport_size({"width": 1080, "height": 700})
        search.fill("title__")
        page.get_by_role("option").filter(has_text="istartswith:").click()
        expect(page.locator("#searchbar")).to_have_value("title__istartswith:")
        query = " OR ".join(["title__istartswith:Creating", "url__icontains:forms"] * 6)
        search.fill(query)
        expanded = search.bounding_box()["height"]
        search.press("Escape")
        search.blur()
        assert search.bounding_box()["height"] < expanded
        expect(page.locator("#searchbar")).to_have_value(query)
        search.focus()
        assert search.bounding_box()["height"] == expanded
        for width in (390, 320):
            page.set_viewport_size({"width": width, "height": 700})
            search.press("ControlOrMeta+a")
            search.press("ArrowRight")
            search.press("ArrowLeft")
            search.blur()
            assert search.evaluate("el => el.scrollTop === 0 && el.scrollLeft === 0 && el.clientHeight <= 32")
            expect(page.locator("#searchbar")).to_have_value(query)
            search.focus()
            if width == 390:
                assert 32 < search.bounding_box()["height"] <= 80
        browser.close()
    assert set(FlatPage.objects.filter(title__icontains="form").values_list("title", flat=True)) == {
        "Form fields",
        "Formsets",
        "<form> HTML form element",
    }
    assert FlatPage.objects.count() == 22
    assert FlatPage.objects.get(registration_required=True).title == "Form fields"


def test_admin_search_operators(admin_client, pages):
    url = "/admin/flatpages/flatpage/"
    popup = admin_client.get(url, {"_popup": "1"})
    assert b"<h1>Select flat page" in popup.content
    page = admin_client.get(url, {"q": "title__istartswith:Creating OR (title:form ~url__icontains:form)"})
    assert page.status_code == 200
    assert "django-search-query-input" in page.content.decode()
    assert {p.title for p in page.context["cl"].result_list} == {"Creating forms from models"}
    for q in ("registration_required__exact:false", "sites__name:django", "title__regex:form", "title__bad:form"):
        assert admin_client.get(url, {"q": q}).context["cl"].result_count == 0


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
    # The bottom actions already include a counter with a selection menu.
    assert response.content.count(b'class="action-summary"') == 1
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
