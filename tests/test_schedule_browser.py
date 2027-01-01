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


def test_weekly_sleep_edits(page, local, monkeypatch):
    from datetime import UTC, datetime
    from importlib import import_module

    db = local[3].database
    monday = datetime(2026, 1, 5, 12, tzinfo=UTC)
    monkeypatch.setattr(
        import_module("postcardscene.web.schedule"), "utc_now", lambda: monday
    )
    windows = tuple(WeeklyWindow(day, 0, 1440, "screensaver") for day in range(7))
    replace_operating_schedule(db, True, windows)
    saved = get_operating_schedule(db)
    page.goto("/local/schedule")
    mode = page.locator("#windows-0-mode")
    save = page.get_by_role("button", name="Save schedule")
    confirm = page.locator("[name=confirm_sleep]")
    mode.select_option("sleep")
    save.press("Enter")
    confirm.wait_for()
    mode.focus()
    mode.select_option("presentation")
    assert get_operating_schedule(db) == saved
    assert not confirm.count()
    browser.expect(mode).to_be_focused()
    mode.select_option("sleep")
    save.tap()
    confirm.wait_for()
    start = page.locator("#windows-0-start")
    start.fill("01:00")
    browser.expect(start).to_be_focused()
    assert not confirm.count()
    save.tap()
    confirm.wait_for()
    page.get_by_text("Cancel", exact=True).press("Enter")
    browser.expect(save).to_be_focused()
    assert start.input_value() == "01:00"
    assert not confirm.count()
    page.get_by_text("Resume schedule now").tap()
    page.get_by_text("Keep editing").tap()
    assert get_operating_schedule(db) == saved


def test_duration_enter_cannot_confirm_sleep(page, local, monkeypatch):
    from postcardscene import playback_client
    from postcardscene.operating_schedule import set_temporary_override

    db = local[3].database
    replace_operating_schedule(db, True, ())
    set_temporary_override(db, "sleep", 10)
    saved = get_operating_schedule(db)
    sample = playback_client.Observation(
        "setup", desired="sleep", phase="maintenance", maintenance_seconds=500
    )
    monkeypatch.setattr(playback_client, "read_status", lambda: sample)
    page.goto("/local/schedule")
    page.select_option("#state", "sleep")
    duration = page.locator("#duration_minutes")
    duration.fill("30")
    duration.press("Enter")
    confirm = page.locator("[name=confirm_sleep]")
    confirm.wait_for()
    page.keyboard.press("Shift+Tab")
    browser.expect(duration).to_be_focused()
    posts = []
    page.on("request", lambda r: posts.append(r) if r.method == "POST" else None)
    duration.press("Enter")
    browser.expect(duration).to_be_focused()
    assert not posts
    assert get_operating_schedule(db) == saved
    assert duration.input_value() == "30"
    page.keyboard.press("Tab")
    browser.expect(confirm).to_be_focused()
    with page.expect_response("**/local/schedule/override") as response:
        page.keyboard.press("Enter")
    assert response.value.status == 302
    assert len(posts) == 1 and "confirm_sleep=" in posts[0].post_data
    assert get_operating_schedule(db).override_revision == saved.override_revision + 1
