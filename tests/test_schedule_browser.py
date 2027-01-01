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


def test_local_settings_and_sleep_keep_weekly_draft_separate(page, local):
    db = local[3].database
    windows = tuple(WeeklyWindow(day, 0, 1440, "screensaver") for day in range(7))
    replace_operating_schedule(db, True, windows)
    page.goto("/local/settings")
    page.fill("#inactivity_minutes", "20")
    page.get_by_role("button", name="Save settings", exact=True).click()
    browser.expect(page.locator("#inactivity_minutes")).to_have_value("20")
    assert get_operating_schedule(db).inactivity_minutes == 20
    page.goto("/local/schedule")
    page.select_option("#state", "sleep")
    page.fill("#duration_minutes", "30")
    start = page.locator("#windows-0-start")
    start.fill("12:34")
    save = page.get_by_role("button", name="Save temporary override")
    save.click()
    page.get_by_text("Keep editing").click()
    assert start.input_value() == "12:34"
    assert get_operating_schedule(db).override_mode is None
    save.click()
    page.get_by_text("Discard and continue").click()
    page.get_by_role("button", name="Replace override").wait_for()
    saved = get_operating_schedule(db)
    assert saved.override_mode == "sleep" and saved.windows == windows
    assert local[3].live
