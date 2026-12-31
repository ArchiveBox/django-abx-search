import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from catalog.models import load_books
from playwright.sync_api import expect, sync_playwright


@pytest.fixture(autouse=True)
def books(transactional_db):
    load_books()


def test_operator_editor_on_phone(live_server):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 640}, is_mobile=True, has_touch=True)
        assert page.goto(live_server.url).ok
        field = page.get_by_role("combobox", name="Search")
        hidden = page.locator("input[name=q]")

        field.tap()
        options = page.locator("[role=option]")
        examples = options.last
        expect(examples.locator(".suggestion-name")).to_have_text("Django SQL Operators:")
        expect(examples).to_contain_text("title__icontains:world")
        expect(examples).to_contain_text("author__istartswith:Jane")
        assert examples.evaluate("row => row.scrollWidth <= row.clientWidth")
        field.press("ArrowUp")
        expect(examples).to_have_attribute("aria-selected", "true")
        field.press("Enter")
        names = options.locator(".suggestion-name")
        expect(names).to_have_text(["title__icontains:world", "author__istartswith:Jane"])
        field.press("Tab")
        expect(hidden).to_have_value("title__icontains:world ")

        def expect_icon_painted(icon):
            # Newly inserted SVG uses resolve on a render frame even when the
            # sprite is already in the browser's HTTP cache.
            page.wait_for_function("use => use.getBBox().width > 0", arg=icon.element_handle())

        expect(field.locator(".filter-badge")).to_have_text("title__icontains:world")
        expect_icon_painted(field.locator(".badge-icon use"))

        field.fill("title__")
        expect(names).to_have_text(["title__icontains:", "title__istartswith:"])
        field.fill("~author__ist")
        expect(names).to_have_text(["author__istartswith:"])
        field.press("Tab")
        expect(hidden).to_have_value("~author__istartswith:")

        query = "(title__icontains:world OR (language:en AND title__istartswith:The))"
        field.fill(query)
        field.press("Escape")
        field.press("Tab")
        expect(hidden).to_have_value(query)
        badges = field.locator(".filter-badge:has(.badge-icon)")
        expect(badges).to_have_text(["title__icontains:world", "language:en", "title__istartswith:The"])
        colors = badges.evaluate_all("badges => badges.map(badge => getComputedStyle(badge).backgroundColor)")
        assert colors[0] == colors[2] != colors[1]

        field.fill('"The Time Machine" title:"The Time Machine" ')
        field.press("Escape")
        field.press("Tab")
        expect(hidden).to_have_value('"The Time Machine" title:"The Time Machine" ')
        expect(field.locator(".exact")).to_have_text('"The Time Machine"')
        expect(field.locator(".exact .badge-icon")).to_have_count(0)
        expect(badges).to_have_text('title:"The Time Machine"')
        expect(field.locator(".badge-icon")).to_have_count(1)

        # Walk across the space back into a badge and undo the edit without disturbing the next term.
        field.fill("title:Emma x")
        field.press("End")
        for key in ("ArrowLeft", "ArrowLeft", "ArrowLeft", "ArrowRight", "Backspace"):
            field.press(key)
        expect(hidden).to_have_value("title:Emm x")
        field.press("Control+z")
        expect(hidden).to_have_value("title:Emma x")

        field.fill("ti")
        option = page.get_by_role("option", name="title:", exact=False)
        expect(option).to_be_visible()
        expect(options.filter(has_text="Django SQL Operators:")).to_have_count(0)
        expect_icon_painted(option.locator("svg use"))
        field.press("Tab")
        expect(hidden).to_have_value("title:")
        suggestion_prefixes = []

        def record_suggestion_request(request):
            params = parse_qs(urlsplit(request.url).query)
            if params.get("operator") == ["title"] and "prefix" in params:
                suggestion_prefixes.extend(params["prefix"])

        page.on("request", record_suggestion_request)
        # Decoration must never detach the text node the browser just edited.
        field.evaluate("""el => {
            window.keptTypingNode = [];
            let node;
            el.addEventListener('input', () => { node = getSelection().focusNode; }, true);
            el.addEventListener('input', () => window.keptTypingNode.push(node.isConnected));
        }""")
        field.press_sequentially("Adve")
        assert page.evaluate("window.keptTypingNode") == [True] * 4
        expect(page.get_by_role("option", name="The Adventures of Sherlock Holmes", exact=True)).to_be_visible()
        if output := os.environ.get("SCREENSHOT_DIR"):
            page.screenshot(path=Path(output) / "titles.png", clip={"x": 0, "y": 0, "width": 320, "height": 350})
        page.get_by_role("option", name="The Adventures of Sherlock Holmes", exact=True).tap()
        expect(hidden).to_have_value('title:"The Adventures of Sherlock Holmes" ')
        assert suggestion_prefixes == ["Adve"]
        field.fill("by:Austen")
        page.get_by_role("option", name="Jane Austen", exact=True).tap()
        expect(hidden).to_have_value('by:"Jane Austen" ')
        field.fill("language:en,f")
        page.get_by_role("option", name="fr", exact=True).tap()
        expect(hidden).to_have_value("language:en,fr ")
        field.fill('language:^"en"$,^f')
        page.get_by_role("option", name="fr", exact=True).tap()
        expect(hidden).to_have_value('language:^"en"$,^fr ')
        field.press("Tab")
        expect(badges).to_have_text('language:^"en"$,^fr')
        field.fill('author:^"Jane"$')
        page.get_by_role("option", name="Jane Austen", exact=True).tap()
        expect(hidden).to_have_value('author:^"Jane Austen"$ ')
        browser.close()


def test_standalone_mobile_search_submits_from_keyboard(live_server):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        desktop = browser.new_page(viewport={"width": 760, "height": 640})
        assert desktop.goto(live_server.url).ok
        expect(desktop.get_by_role("button", name="Search", exact=True)).to_be_visible()
        field = desktop.get_by_role("combobox", name="Search")
        field.click()
        expect(desktop.get_by_role("option")).to_have_count(5)
        field.press("ArrowDown")
        if output := os.environ.get("SCREENSHOT_DIR"):
            desktop.screenshot(path=Path(output) / "suggestions.png", clip={"x": 0, "y": 0, "width": 760, "height": 370})
        field.fill('language:en author:"Arthur Conan Doyle"')
        field.press("Enter")
        expect(desktop.get_by_role("listitem")).to_have_count(4)
        if output:
            desktop.screenshot(path=Path(output) / "results.png", clip={"x": 0, "y": 0, "width": 760, "height": 340})
        field.fill("author__icontains:Doyle")
        field.press("Enter")
        expect(desktop.get_by_role("listitem")).to_have_count(4)
        assert all("Arthur Conan Doyle" in row for row in desktop.get_by_role("listitem").all_text_contents())
        for width in (320, 430, 844):
            phone = browser.new_page(viewport={"width": width, "height": 400}, is_mobile=True, has_touch=True, color_scheme="dark")
            assert phone.goto(live_server.url).ok
            expect(phone.locator('button[type="submit"]')).to_be_hidden()
            editor = phone.get_by_role("combobox", name="Search")
            expect(editor).to_have_attribute("enterkeyhint", "search")
            expect(editor).not_to_be_focused()
            editor.tap()
            expect(editor).to_be_focused()
            examples = phone.get_by_role("option", name="Django SQL Operators:")
            expect(examples).to_be_visible()
            expect(examples).to_contain_text("title__icontains:world")
            examples.tap()
            phone.get_by_role("option", name="title__icontains:world", exact=True).tap()
            expect(phone.locator("input[name=q]")).to_have_value("title__icontains:world ")
            expect(editor.locator(".filter-badge")).to_have_text("title__icontains:world")
            control = phone.locator(".django-query-control")
            expect(control).to_have_css("background-color", "rgb(30, 30, 30)")
            phone.emulate_media(color_scheme="light")
            expect(control).to_have_css("background-color", "rgb(255, 255, 255)")
            editor.fill('title:"Pride and Prejudice"')
            editor.press("Enter")
            expect(phone.get_by_role("listitem")).to_have_count(1)
            expect(phone.get_by_role("listitem")).to_contain_text("Pride and Prejudice")
            phone.close()
        browser.close()
