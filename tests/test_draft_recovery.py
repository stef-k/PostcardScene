"""Guided draft failure and navigation outcomes in real Chrome."""

import re

from test_photo_recovery import (
    browser,
    draft,
    preview,
    start,
)
from test_photo_recovery import (
    configured as configured,
)
from test_photo_recovery import (
    endpoints as endpoints,
)
from test_photo_recovery import (
    journey as journey,
)
from test_photo_recovery import (
    managed_configuration as managed_configuration,
)
from test_photo_recovery import (
    page as page,
)
from test_photo_recovery import (
    scheduled_host as scheduled_host,
)
from test_presentations import save, show


def test_failed_add_then_remove(page, journey):
    _, post, db, _, _, first, second = journey
    url, _ = preview(post, draft(first))
    page.set_viewport_size({"width": 1366, "height": 800})
    page.goto(url)
    page.fill("#path", str(second))
    page.press("#path", "Enter")
    with db.engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TRIGGER reject AFTER UPDATE ON photo_draft "
            "BEGIN SELECT RAISE(ABORT,'reject'); END"
        )
    page.click("#add-folder")
    page.wait_for_selector("#retry")
    assert "Reload before" not in page.inner_text("#reason")
    page.fill("#name", "Keep this name")
    with db.engine.begin() as conn:
        conn.exec_driver_sql("DROP TRIGGER reject")
    page.click("[data-remove]")
    browser.expect(page.locator("#error")).to_be_focused()
    assert page.is_visible("#retry") and page.is_disabled("#preview")
    page.click("#close")
    page.press("#discard", "Enter")
    page.click("#close")
    page.wait_for_url("**/presentations")
    page.get_by_role("link", name="Resume Keep this name").click()
    assert page.locator("article").get_attribute("data-path") == str(first)
    assert page.is_disabled("#save")
    page.click("[data-remove]")
    browser.expect(page.locator("article")).to_have_count(0)


def test_interrupted_settings_then_conflict(page, journey):
    _, post, *_ = journey
    url, revision = start(post)
    page.goto(url)
    page.route("**/draft/*", lambda route: route.abort(), times=1)
    page.fill("#name", "Local")
    page.wait_for_selector("#retry")
    assert "still matched" in page.inner_text("#reason")
    post(action="rename", id=url.split("/")[-1], revision=revision, name="Elsewhere")
    page.click("#retry")
    page.wait_for_selector("#reload")
    assert page.input_value("#name") == "Local" and not page.is_editable("#name")
    assert page.is_disabled("#mode") and page.is_hidden("#retry")
    assert page.is_disabled("#preview") and page.is_disabled("#save")
    page.click("#leave")
    page.get_by_role("link", name="Resume Elsewhere").wait_for()


def test_consumption_back_and_delete(page, journey):
    _, post, _, _, _, folder, _ = journey
    for _ in range(6):
        start(post)
    url, _ = preview(post, draft(folder))
    page.goto(url)
    page.click("#preview")
    page.click("#save")
    page.get_by_text("The draft was removed.", exact=False).wait_for()
    page.go_back()
    recovery = page.locator("#recovery")
    browser.expect(recovery).to_be_focused()
    browser.expect(recovery).to_be_in_viewport(ratio=1)
    assert "no longer available" in recovery.inner_text()
    page.locator("summary.delete-toggle").first.press("Enter")
    page.locator("[value=delete]").first.press("Enter")
    browser.expect(page.locator("#deleted")).to_be_in_viewport(ratio=1)
    target = page.locator("a[id^=draft-]").first
    browser.expect(target).to_be_focused()
    assert target.get_attribute("aria-describedby") == "deleted"
    assert "Draft deleted" not in page.request.get("/presentations").text()


def test_delete_without_scripts(page, journey):
    for _ in range(9):
        start(journey[1])
    plain = page.context.browser.new_context(
        java_script_enabled=False,
        storage_state=page.context.storage_state(),
        viewport={"width": 320, "height": 720},
    ).new_page()
    plain.goto(page.url + "presentations")
    resume = plain.locator("a[id^=draft-]").nth(7).get_attribute("id")
    plain.locator("summary.delete-toggle").nth(6).press("Enter")
    plain.locator("[value=delete]").nth(6).press("Enter")
    target = plain.locator("#" + resume)
    browser.expect(target).to_have_attribute("aria-describedby", "deleted")
    browser.expect(target).to_be_in_viewport(ratio=1)
    browser.expect(plain.locator("#deleted")).to_be_in_viewport(ratio=1)


def cancel_delete(tab, panel, scripted):
    summary = panel.locator("summary")
    confirm = panel.locator("button[aria-label^=Delete]")
    for key in ("Enter", "Space"):
        browser.expect(summary).to_have_accessible_name(re.compile("^Delete "))
        summary.press(key)
        browser.expect(confirm).to_be_visible()
        if scripted:
            tab.keyboard.press("Tab")
            browser.expect(panel.get_by_text("Cancel", exact=True)).to_be_focused()
        else:
            browser.expect(summary).to_be_focused()
            browser.expect(summary).to_have_accessible_name(re.compile("^Cancel "))
        tab.keyboard.press("Tab")
        browser.expect(confirm).to_be_focused()
        tab.keyboard.press("Shift+Tab")
        tab.keyboard.press(key)
        browser.expect(confirm).to_be_hidden()
        browser.expect(summary).to_be_focused()
        tab.keyboard.press("Tab")
        browser.expect(confirm).not_to_be_focused()


def cancel_rename(tab, scripted):
    panel = tab.locator("details:has(button[value=rename])")
    summary = panel.locator("summary")
    name = panel.locator("input")
    delete = tab.locator("details:has(button[value=delete])")
    original = name.input_value()
    for key in ("Enter", "Space"):
        browser.expect(summary).to_have_accessible_name(re.compile("^Rename "))
        summary.press(key)
        tab.keyboard.press("Tab")
        browser.expect(name).to_be_focused()
        name.fill("Unsaved")
        tab.keyboard.press("Enter")
        browser.expect(name).to_be_focused()
        if key == "Enter":
            cancel_delete(tab, delete, scripted)
            browser.expect(name).to_have_value("Unsaved")
            name.focus()
        if scripted:
            tab.keyboard.press("Tab")
            browser.expect(panel.locator("[value=rename]")).to_be_focused()
            tab.keyboard.press("Tab")
            browser.expect(panel.get_by_text("Cancel", exact=True)).to_be_focused()
        else:
            tab.keyboard.press("Shift+Tab")
            browser.expect(summary).to_be_focused()
            browser.expect(summary).to_have_accessible_name(re.compile("^Cancel "))
        tab.keyboard.press(key)
        browser.expect(name).to_be_hidden()
        browser.expect(name).to_have_value(original if scripted else "Unsaved")
        browser.expect(summary).to_be_focused()
        tab.keyboard.press("Tab")
        browser.expect(delete.locator("summary")).to_be_focused()
        tab.keyboard.press("Shift+Tab")
        browser.expect(summary).to_be_focused()


def test_cancel_rename_and_deletion(page, journey):
    client, post, _, _, _, first, second = journey
    show(client, post, save(post, draft(first)))
    target = save(post, draft(second)).split("/")[-1]
    start(post)
    posts = []
    for scripted in (False, True):
        tab = page.context.browser.new_context(
            java_script_enabled=scripted, storage_state=page.context.storage_state()
        ).new_page()
        tab.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
        for width in (320, 1366):
            tab.set_viewport_size({"width": width, "height": 720})
            tab.goto(page.url + "presentations")
            panels = tab.locator("details:has(button[aria-label^=Delete])")
            browser.expect(panels).to_have_count(2)
            cancel_delete(
                tab, panels.filter(has=tab.locator("[type=submit]")), scripted
            )
            cancel_rename(tab, scripted)
            tab.goto(page.url + f"sequences/{target}/edit")
            tab.fill("#name", "Unsaved")
            cancel_delete(
                tab, tab.locator("details:has(button[aria-label^=Delete])"), scripted
            )
            assert tab.input_value("#name") == "Unsaved"
            assert not posts
        tab.context.close()
