"""Guided draft failure and navigation outcomes in real Chrome."""

import re

import pytest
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
from test_presentations import field, save, show, snapshot


@pytest.mark.parametrize("anchor", ["playback", "browse", "scroll-away"])
def test_delayed_editor_jump(page, journey, anchor):
    url, _ = start(journey[1])
    page.set_viewport_size({"width": 320, "height": 720})
    held = []
    page.route("**/photo-editor.js", held.append, times=1)
    with page.expect_request("**/photo-editor.js"):
        page.goto(url, wait_until="commit")
    target = "#playback" if anchor == "scroll-away" else "#" + anchor
    page.click(f'[href="{target}"]')
    browser.expect(page.locator(target)).to_be_focused()
    if anchor == "scroll-away":
        page.mouse.wheel(0, -3000)
        browser.expect(page.locator("h1")).to_be_in_viewport()
    held.pop().continue_()
    page.wait_for_selector("#workspace:enabled")
    page.evaluate(
        "new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    if anchor == "scroll-away":
        assert page.evaluate("scrollY") == 0
        return
    bar = page.locator(".sticky-top").bounding_box()
    controls = [target + " h2"]
    if anchor == "playback":
        controls.extend(["#name", "#seconds"])
    for selector in controls:
        box = page.locator(selector).bounding_box()
        assert bar["y"] + bar["height"] <= box["y"] < box["y"] + box["height"] <= 720


def test_delayed_editor_on_active_copy(page, journey):
    client, post, db, _, _, folder, _ = journey
    active = save(post, draft(folder, seconds="2"))
    show(client, post, active)
    identity = int(active.split("/")[-1])
    original = snapshot(db, identity)
    copy = post(
        action="copy",
        original=field(client.get("/presentations"), "original"),
        source=identity,
    )
    held = []
    page.route("**/photo-editor.js", held.append, times=1)
    with page.expect_request("**/photo-editor.js"):
        page.goto(copy.request.path, wait_until="commit")
    page.wait_for_selector("#seconds")
    assert "Draft saved" not in page.inner_text("#status")
    for selector in ("#seconds", "#name", "[value=cover]", "#mode", "#close"):
        assert page.is_disabled(selector)
    assert page.is_disabled("#preview") and page.is_disabled("#save")
    held.pop().continue_()
    browser.expect(page.locator("#preview")).to_be_enabled()
    assert page.input_value("#seconds") == "2"
    assert page.inner_text("#status").startswith("Draft saved")

    page.route("**/draft/*", held.append, times=1)
    with page.expect_request("**/draft/*"):
        page.fill("#name", "Summer")
        page.keyboard.press("Tab")
    browser.expect(page.locator("#seconds")).to_be_focused()
    page.fill("#seconds", "18")
    page.click("#close")
    assert page.inner_text("#status") == "Saving…"
    assert page.is_disabled("#preview") and page.is_disabled("#save")
    held.pop().continue_()
    page.get_by_role("link", name="Resume Summer").click()
    assert page.input_value("#seconds") == "18"
    page.check("[value=cover]")
    page.select_option("#mode", "shuffle")
    page.click("#preview")
    page.click("#save")
    page.get_by_text("Saved inactive.", exact=False).wait_for()
    assert "Summer" in page.inner_text("h2")
    assert "Fill · 18 seconds per photo · Shuffle" in page.inner_text("section")
    assert snapshot(db, identity) == original


def test_editor_import_failure(page, journey):
    _, post, _, _, _, folder, _ = journey
    url, _ = preview(post, draft(folder))
    page.route("**/photo-selection.js", lambda route: route.abort(), times=1)
    page.goto(url)
    status = page.inner_text("#status")
    assert "Draft saved" not in status and "reload" in status
    assert page.is_disabled("#name") and page.is_disabled("#seconds")
    assert page.is_disabled("#preview") and page.is_disabled("#close")
    page.click('[href="#playback"]')
    browser.expect(page.locator("#playback h2")).to_be_in_viewport(ratio=1)
    toolbar = page.locator(".sticky-top").bounding_box()
    assert toolbar["y"] + toolbar["height"] <= page.locator("#name").bounding_box()["y"]
    page.reload()
    assert page.is_editable("#name") and page.is_enabled("#preview")
    page.click('[href="#playback"]')
    for width in (1280, 320):
        page.set_viewport_size({"width": width, "height": 720})
        browser.expect(page.locator("#playback h2")).to_be_in_viewport(ratio=1)
        browser.expect(page.locator("#seconds")).to_be_in_viewport(ratio=1)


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
    browser.expect(plain.locator("#deleted")).to_be_focused()
    plain.keyboard.press("Tab")
    browser.expect(target).to_be_focused()


def cancel_delete(tab, panel, scripted):
    summary = panel.locator("summary")
    confirm = panel.locator("button[aria-label^=Delete]")
    for key in ("Enter", "Space"):
        browser.expect(summary).to_have_accessible_name(re.compile("^Delete "))
        summary.press(key)
        browser.expect(confirm).to_be_visible()
        assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert "X" * 128 in panel.locator("p").inner_text()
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


@pytest.mark.parametrize("scripted", [False, True])
def test_rejected_rename(page, journey, scripted):
    client, post, db, _, _, folder, _ = journey
    active = save(post, draft(folder))
    show(client, post, active)
    identity = int(active.split("/")[-1])
    original = snapshot(db, identity)
    url, revision = start(post)
    key = url.split("/")[-1]
    post(action="rename", id=key, revision=revision, name="Original")
    start(post)
    tab = page.context.browser.new_context(
        java_script_enabled=scripted, storage_state=page.context.storage_state()
    ).new_page()
    tab.goto(page.url + "presentations")
    panel = tab.locator(f"form:has(#draft-{key}) details:has([value=rename])")
    name = panel.locator("input")
    panel.locator("summary").click()
    submitted = "X" * 129
    name.fill(submitted)
    with tab.expect_response(lambda r: r.request.method == "POST") as response:
        panel.locator("[value=rename]").click()
    assert response.value.status == 409
    browser.expect(name).to_be_focused(timeout=1500)
    browser.expect(name).to_have_value(submitted)
    browser.expect(name).to_have_accessible_description("Enter up to 128 characters.")
    browser.expect(panel.get_by_text("Enter up to 128 characters.")).to_be_visible()
    assert tab.locator("details[open]").count() == 1
    assert 'value="Original"' in client.get(url).text
    cancel = panel.locator("button[type=button]" if scripted else "summary")
    cancel.click()
    browser.expect(name).to_be_hidden()
    panel.locator("summary").click()
    browser.expect(name).to_have_value("Original" if scripted else submitted)
    name.fill(submitted[:128])
    panel.locator("[value=rename]").click()
    browser.expect(tab.locator(f"#draft-{key}")).to_have_accessible_name(
        re.compile("Resume " + submitted[:128])
    )
    assert snapshot(db, identity) == original
    tab.context.close()


def test_cancel_rename_and_deletion(page, journey):
    client, post, _, _, _, first, second = journey
    show(client, post, save(post, draft(first)))
    name = "X" * 128
    target = save(post, draft(second, name=name)).split("/")[-1]
    url, revision = start(post)
    post(action="rename", id=url.split("/")[-1], revision=revision, name=name)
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


def test_browse_and_skip_in_resumed_draft(page, journey):
    _, post, _, _, _, folder, _ = journey
    for i in range(36):
        (folder / f"{i}.jpg").touch()
    url, _ = start(post)
    page.goto(url)
    page.select_option("#kind", "mounted_directory")
    page.get_by_role("button", name="Browse folders").press("Enter")
    browser.expect(page.locator("[data-root]")).to_be_focused()
    assert page.input_value("#kind") == "mounted_directory"
    assert not page.input_value("#path")
    page.select_option("#kind", "local_directory")
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    page.wait_for_selector("#list")
    held = []
    page.route("**/draft/*", held.append, times=1)
    with page.expect_request("**/draft/*"):
        page.click("#list")
    assert page.is_disabled("[data-video-preview] form button")
    held.pop().continue_()
    page.check('[value="blue.png"]')
    page.get_by_role("link", name="Skip to Videos").press("Enter")
    browser.expect(page.locator("#videos")).to_be_focused()
    page.keyboard.press("Tab")
    browser.expect(page.locator("#video-name")).to_be_focused()
    assert page.is_checked('[value="blue.png"]')
    page.fill("#name", "Colors")
    page.fill("#seconds", "17")
    page.click("#close")
    page.get_by_role("link", name="Resume Colors").click()
    assert page.url.endswith(url) and page.input_value("#seconds") == "17"
    assert page.locator("[data-photo]").get_attribute("data-photo") == "blue.png"
    (folder / "blue.png").rename(folder / "away.png")
    page.click("#preview")
    browser.expect(page.locator("#retry")).to_be_visible()
    assert page.is_disabled("#save")
    (folder / "away.png").rename(folder / "blue.png")
    page.click("#retry")
    browser.expect(page.locator("#samples")).to_be_focused()
    page.fill("#seconds", "18")
    assert page.is_disabled("#save") and not page.locator("#samples").count()
