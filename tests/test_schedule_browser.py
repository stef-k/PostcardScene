"""Local Schedule with authenticated Flask requests and optional Chromium."""

from urllib.parse import urlsplit

import pytest
from test_local_visit import local as local

from postcardscene.operating_schedule import (
    WeeklyWindow,
    get_operating_schedule,
    replace_operating_schedule,
)

browser = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def page(local):
    _, client, _, _ = local

    def serve(route):
        request = route.request
        response = client.open(
            urlsplit(request.url).path,
            method=request.method,
            data=request.post_data,
            content_type=request.headers.get("content-type"),
        )
        route.fulfill(
            status=response.status_code,
            headers=dict(response.headers),
            body=response.data,
        )

    with browser.sync_playwright() as pw:
        chrome = pw.chromium.launch(channel="chrome")
        tab = chrome.new_page(has_touch=True, base_url="http://localhost:8080")
        tab.route("**/*", serve)
        tab.set_default_timeout(4000)
        yield tab
        chrome.close()


def test_cancel_sleep_keeps_weekly_edit(page, local):
    db = local[3].database
    windows = tuple(WeeklyWindow(day, 0, 1440, "screensaver") for day in range(7))
    replace_operating_schedule(db, True, windows)
    saved = get_operating_schedule(db)
    page.goto("/local/schedule")
    page.select_option("#state", "sleep")
    page.fill("#duration_minutes", "30")
    save = page.get_by_role("button", name="Save temporary override")
    save.click()
    cancel = page.get_by_text("Cancel", exact=True)
    cancel.wait_for()
    start = page.locator("#windows-0-start")
    start.fill("12:34")
    start.press("Shift+ArrowLeft")
    cancel.press("Enter")
    cancel.wait_for(state="detached")
    assert start.input_value() == "12:34"
    assert start.evaluate("e => [e.selectionStart, e.selectionEnd]") == [4, 5]
    browser.expect(save).to_be_focused()
    assert not page.locator("[name=confirm_sleep]").count()
    save.click()
    page.get_by_text("Keep editing").click()
    assert start.input_value() == "12:34"
    assert get_operating_schedule(db) == saved
