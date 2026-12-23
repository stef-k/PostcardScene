"""Rendered draft recovery with Chrome and optional Playwright."""

from threading import Thread

import pytest
from test_presentations import (
    configured as configured,
)
from test_presentations import (
    convert,
    draft,
    preview,
    start,
)
from test_presentations import (
    endpoints as endpoints,
)
from test_presentations import (
    journey as journey,
)
from test_presentations import (
    managed_configuration as managed_configuration,
)
from test_presentations import (
    scheduled_host as scheduled_host,
)
from werkzeug.serving import make_server

browser = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def page(journey):
    client = journey[0]
    with (
        make_server("127.0.0.1", 0, client.application, threaded=True) as server,
        browser.sync_playwright() as pw,
    ):
        base = f"http://127.0.0.1:{server.server_port}"
        chrome = pw.chromium.launch(channel="chrome")
        tab = chrome.new_context(
            base_url=base, viewport={"width": 320, "height": 800}
        ).new_page()
        tab.set_default_timeout(5000)
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            tab.goto("/login")
            tab.fill("[name=username]", "admin")
            tab.fill("[name=password]", "sources test password")
            tab.press("[name=password]", "Enter")
            tab.wait_for_url(base + "/")
            yield tab
        finally:
            server.shutdown()
            thread.join()
            chrome.close()


def rapid_checks_and_up(page):
    # All three events reach the editor before the first fetch can resolve.
    page.evaluate("""() => {
        for (const name of ['green.png', 'red.png'])
            document.querySelector('[name=pick][value="' + name + '"]').click();
        document.querySelector('#back + [data-browse]').click();
    }""")


def test_selection_recovery(page, journey):
    _, post, db, _, _, folder, _ = journey
    url, _ = start(post)
    page.goto(url)
    page.fill("#name", "Colors")
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    page.click("#list")
    page.check('[value="blue.png"]')
    page.wait_for_selector('[data-photo="blue.png"]', state="attached")
    picks = page.locator("[name=pick]:checked")
    for action in ("discard", "retry"):
        with db.engine.begin() as conn:
            conn.exec_driver_sql(
                "CREATE TRIGGER reject AFTER UPDATE ON photo_draft "
                "BEGIN SELECT RAISE(ABORT,'reject'); END"
            )
        rapid_checks_and_up(page)
        page.wait_for_selector("#retry")
        assert "Folder unchanged" in page.inner_text("#reason")
        assert page.inner_text("#location") == f"Local · {folder}"
        assert page.is_disabled("#back")
        assert picks.count() == 3 and page.is_disabled("#preview")
        with db.engine.begin() as conn:
            conn.exec_driver_sql("DROP TRIGGER reject")
        if action == "retry":
            page.evaluate("""() => {
                const status = document.querySelector('#status');
                window.savedCounts = [];
                new MutationObserver(() => {
                    if (status.textContent.startsWith('Draft saved'))
                        savedCounts.push(document.querySelectorAll('[data-photo]').length);
                }).observe(status, {childList: true});
            }""")
        page.click("#" + action)
        page.locator("#status").filter(has_text="Draft saved").wait_for()
        if action == "discard":
            assert picks.count() == 1 and page.is_checked('[value="blue.png"]')
    assert page.evaluate("window.savedCounts") == [3]
    assert picks.count() == 3
    page.click("#preview")
    page.wait_for_selector("#result img")
    page.click("#save")
    page.get_by_text("Saved inactive.", exact=False).wait_for()
    assert page.locator("section li").all_text_contents() == [
        "blue.png",
        "green.png",
        "red.png",
    ]


@pytest.mark.parametrize("failure", ["lost_reply", "deleted"])
def test_stopped_queue(page, journey, failure):
    _, post, _, _, _, folder, _ = journey
    url, revision = start(post)
    page.goto(url)
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    page.click("#list")
    page.wait_for_selector("[name=pick]")

    def lose_reply(route):
        assert route.fetch().ok
        route.abort()

    if failure == "lost_reply":
        page.route("**/draft/*", lose_reply, times=1)
    else:
        post(action="delete", id=url.split("/")[-1], revision=revision)
    rapid_checks_and_up(page)
    page.wait_for_selector("#manager" if failure == "deleted" else "#reload")
    assert "Folder unchanged" in page.inner_text("#reason")
    assert page.inner_text("#location") == f"Local · {folder}"
    assert page.is_disabled("#back")
    assert page.is_hidden("#retry") and page.is_disabled("#preview")
    assert page.locator("[name=pick]:checked").count() == 2
    page.reload()
    if failure == "deleted":
        page.get_by_text("This draft is no longer available.", exact=False).wait_for()
        return
    assert page.locator("[data-photo]").evaluate_all(
        "rows => rows.map(r => r.dataset.photo)"
    ) == ["green.png"]


def test_consumed_draft_manager(page, journey):
    _, post, _, _, _, folder, _ = journey
    other, _ = start(post)
    url, ready = preview(post, draft(folder))
    assert convert(post, url, ready).json["url"]
    page.goto(url)
    page.get_by_text("This draft is no longer available.", exact=False).wait_for()
    page.click("#create")
    assert page.locator("#workspace").count() == 1
    cursor = f"at=1&key={other.split('/')[-1]}&previous=1"
    page.goto(f"{url}?{cursor}")
    form = page.locator(f'form:has(a[href="{other}"])')
    assert form.get_attribute("action") == f"/presentations?{cursor}"
    form.get_by_text("Rename", exact=True).click()
    form.locator("[name=name]").fill("Still editable")
    form.locator("[value=rename]").click()
    page.get_by_role("heading", name="Still editable").wait_for()


@pytest.mark.parametrize("pick", [False, True])
def test_video_reflow(page, journey, pick):
    from test_canvas_video_browser import media_fixture

    _, post, _, _, _, folder, _ = journey
    media_fixture(folder / "clip.webm")
    desktop = {"width": 1366, "height": 800}
    mobile = {"width": 360, "height": 680}
    page.set_viewport_size(desktop)
    page.goto(start(post)[0])
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    page.click("#list")
    if pick:
        page.check('[value="blue.png"]')
        page.wait_for_selector('[data-photo="blue.png"]', state="attached")
    video = page.locator("[data-video-preview] video")
    stop = page.locator("[data-stop]")
    settled = "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
    for viewport in (mobile, desktop):
        page.click("[data-video]")
        browser.expect(video).to_have_js_property("readyState", 4)
        assert video.evaluate("v => v.controls && v.muted && !v.paused")
        video.evaluate("v => v.muted = false")
        browser.expect(video).to_be_in_viewport()
        browser.expect(stop).to_be_in_viewport()
        page.set_viewport_size(viewport)
        page.evaluate(settled)
        if not video.evaluate("v => v.paused"):
            for control in (video, stop):
                browser.expect(control).to_be_in_viewport(ratio=1)
        stop.click()
        assert video.evaluate("v => v.paused && !v.hasAttribute('src')")
        assert page.locator("[name=pick]:checked").count() == int(pick)

    # Fullscreen can restore the inline layout without another resize.
    page.click("[data-video]")
    browser.expect(video).to_have_js_property("readyState", 4)
    if not pick:
        video.evaluate("v => v.muted = false")
    video.evaluate("v => v.requestFullscreen()")
    page.set_viewport_size(mobile)
    page.evaluate(settled)
    assert video.evaluate("v => document.fullscreenElement === v && !v.paused")
    page.evaluate("document.exitFullscreen()")
    browser.expect(video).to_have_js_property("paused", True, timeout=1000)
    assert video.evaluate(
        "v => !v.ended && v.getBoundingClientRect().top > innerHeight"
    )
    browser.expect(video).to_be_focused()
    video.scroll_into_view_if_needed()
    video.evaluate("v => v.play()")
    assert video.evaluate("v => !v.paused")
    stop.click()


@pytest.mark.parametrize("width", [320, 1366])
def test_play_from_listing_after_mount_declaration(page, journey, monkeypatch, width):
    from test_canvas_video_browser import media_fixture
    from test_guided_photos import declare_mount
    from test_mounted_photos import mounted_worker
    from test_video_preview import mounted_video

    from postcardscene.runtime import photo_listener, preview_workers

    _, post, db, _, _, photos, _ = journey
    folder = photos.parent / "share"
    folder.mkdir()
    media_fixture(folder / "clip.webm")
    page.set_viewport_size({"width": width, "height": 800})
    url, _ = start(post)
    page.goto(url)
    page.fill("#name", "Colors")
    page.fill("#path", str(photos))
    page.press("#path", "Enter")
    page.click("#list")
    page.check('[value="blue.png"]')
    page.wait_for_selector('[data-photo="blue.png"]', state="attached")
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    play = page.locator("[data-video]")
    video = page.locator("[data-video-preview] video")
    status = page.locator("[data-video-preview]").get_by_role("status")
    play.click()
    browser.expect(status).to_have_text("clip.webm")
    page.click("[data-stop]")
    declare_mount(db, folder)
    with page.expect_response("**/setup/video") as selection:
        play.click()
    assert selection.value.status == 409
    browser.expect(status).to_have_text(
        "This folder is reserved for Network. Choose Network (NAS), "
        "reopen the folder and select the video again.",
        timeout=1500,
    )
    browser.expect(status).to_be_focused()
    browser.expect(status).to_be_in_viewport(ratio=1)
    assert video.evaluate("v => v.paused && !v.hasAttribute('src')")
    assert page.input_value("#kind") == "local_directory"
    page.click("#list")
    browser.expect(
        page.get_by_text("Choose Network for mounted folders.", exact=False).first
    ).to_be_visible()

    monkeypatch.setattr(photo_listener, "_worker", mounted_worker)
    monkeypatch.setattr(preview_workers, "read_video", mounted_video)
    page.select_option("#kind", "mounted_directory")
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    browser.expect(page.locator("#location")).to_contain_text("Network")
    play.click()
    browser.expect(status).to_have_text("clip.webm")
    page.click("[data-stop]")
    page.reload()
    browser.expect(page.locator("#name")).to_have_value("Colors")
    browser.expect(page.locator('[data-photo="blue.png"]')).to_have_count(1)


def test_video_failure_belongs_to_current_play(page, journey):
    _, post, _, _, _, folder, _ = journey
    page.goto(start(post)[0])
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    status = page.locator("[data-video-preview]").get_by_role("status")
    name = page.locator("#video-name")
    name.fill("missing.webm")
    name.press("Enter")
    browser.expect(status).to_contain_text("Video unavailable.")
    page.route(
        "**/setup/video", lambda r: r.fulfill(status=409, json={"error": "stale"})
    )
    name.fill("changed.webm")
    name.press("Enter")
    browser.expect(status).to_contain_text("Video unavailable.")
    # Hold the conflict body after headers arrive, past the next Play.
    page.evaluate("""() => {
        Response.prototype.json = () => new Promise(resolve => {
            window.release = () => resolve({error: "network_reserved"});
        });
    }""")
    name.press("Enter")
    page.wait_for_function("() => !!window.release")
    page.route("**/setup/video", lambda r: r.fulfill(status=401))
    name.fill("other.webm")
    name.press("Enter")
    browser.expect(status).to_contain_text("Sign in again")
    page.evaluate("() => { release(); return new Promise(requestAnimationFrame); }")
    browser.expect(status).to_contain_text("Sign in again")


@pytest.mark.parametrize("logout", [False, True], ids=["rename", "logout"])
def test_delayed_inspection(page, journey, logout):
    _, post, _, _, _, folder, _ = journey
    url, revision = start(post)
    page.goto(url)
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    page.click("#list")
    view = page.locator('[data-inspect="red.png"]')
    view.wait_for()
    other = page.context.new_page()
    other.set_default_timeout(5000)
    other.set_viewport_size({"width": 1366, "height": 800})
    other.goto(url)

    def delay(route):
        response = route.fetch()
        assert response.ok and response.json()["photo"]
        if logout:
            other.get_by_text("Log out all sessions").click()
            other.wait_for_url("**/login*")
            assert other.request.get(url, max_redirects=0).status == 302
        else:
            with other.expect_response("**/draft/*") as saved:
                other.fill("#name", "Changed elsewhere")
            assert saved.value.json()["revision"] != revision

        route.fulfill(response=response)

    page.route("**/draft/*", delay, times=1)
    view.click()
    guidance = "Sign in" if logout else "Draft changed"
    page.get_by_text("Loading photo…").wait_for(state="hidden")
    image = page.locator("#inspection img")
    assert image.is_hidden() and image.get_attribute("src") is None
    browser.expect(page.locator("#photo-status")).to_contain_text(guidance)
    page.keyboard.press("Escape")
    assert not page.is_editable("#name") and page.is_disabled("#preview")
    assert page.inner_text("#status") == "Saving stopped"


@pytest.fixture
def listing(page, journey):
    _, post, _, _, _, folder, _ = journey
    url, revision = start(post)
    names = [f"IMG{i:03}.png" for i in range(90)]
    names[:20] = [f"Διακοπές στη θάλασσα — {name}" for name in names[:20]]
    for name in names:
        (folder / name).touch()
    groups = [(folder, names[:20])]
    for index in range(4):
        group = folder / f"Εκδρομή {index}"
        group.mkdir()
        for name in names[20:22]:
            (group / name).touch()
        groups.append((group, names[20:22]))
    for path, picks in groups:
        added = post(
            url,
            action="add",
            revision=revision,
            kind="local_directory",
            path=str(path),
            pick=picks,
        )
        revision = added.json["revision"]
    assert added.json["count"] == 28
    page.goto(url)
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    page.click("#list")
    view = page.locator('[data-inspect="IMG060.png"]')
    view.wait_for()
    page.eval_on_selector("#choices details", "e => e.open = true")
    view.evaluate(
        'e => {e.focus({preventScroll:true}); e.scrollIntoView({block:"center", behavior:"instant"})}'
    )
    return view


def test_selection_round_trip(page, listing):
    view = listing
    top = view.bounding_box()["y"]
    page.click("#toggle")
    bar = page.locator("#workspace > nav").bounding_box()
    assert page.locator("#selection h2").bounding_box()["y"] >= bar["height"]
    assert page.is_visible("#choices details[open]")
    page.click('[href="#browse"]')
    assert view.evaluate("e => e === document.activeElement")
    assert view.bounding_box()["y"] == pytest.approx(top, abs=1)
    page.click("#toggle")
    page.set_viewport_size({"width": 1366, "height": 768})
    browser.expect(page.locator("#selection h2")).to_be_in_viewport(ratio=1)
    view.evaluate('e => e.closest(".photo-row").remove()')
    page.click("#return")
    assert page.evaluate("document.activeElement.dataset.inspect") == "IMG061.png"


@pytest.mark.parametrize("height", [720, 800])
@pytest.mark.parametrize("widths", [(320, 360, 768), (768, 991, 1366)])
def test_selection_sequential_resize(page, listing, height, widths):
    page.set_viewport_size({"width": widths[0], "height": height})
    listing.evaluate('e => e.scrollIntoView({block:"center", behavior:"instant"})')
    page.click("#toggle")
    for width in widths:
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate(
            "new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
        )
        bar = page.locator("#workspace > nav").bounding_box()
        heading = page.locator("#selection h2").bounding_box()
        assert bar["y"] + bar["height"] <= heading["y"] <= height - heading["height"]
        assert page.evaluate("scrollY > 0 && document.activeElement.id === 'selection'")
        assert page.locator("#choices details").evaluate_all(
            "groups => groups.map(group => group.open)"
        ) == [True, False, False, False, False]


def test_selection_resize(page, listing):
    page.set_viewport_size({"width": 360, "height": 800})
    page.click("#toggle")
    page.mouse.move(150, 500)
    page.mouse.wheel(0, 1450)
    browser.expect(page.locator("#selection h2")).not_to_be_in_viewport()
    browser.expect(page.locator("#selection")).to_be_in_viewport()
    top = page.evaluate("scrollY")
    page.set_viewport_size({"width": 355, "height": 800})
    page.evaluate(
        "new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    assert page.evaluate("scrollY") == pytest.approx(top, abs=1)


def test_selection_repeat(page, listing):
    page.eval_on_selector("#choices details", "e => e.open = false")
    page.set_viewport_size({"width": 1366, "height": 768})
    listing.evaluate('e => e.scrollIntoView({block:"center", behavior:"instant"})')
    page.click("#toggle")
    row = page.locator('[data-inspect="IMG033.png"]')
    page.mouse.move(300, 500)
    page.mouse.wheel(0, round(row.bounding_box()["y"] - 75))
    browser.expect(row).to_be_in_viewport(ratio=1)
    browser.expect(page.locator("#selection")).not_to_be_in_viewport()
    top = page.evaluate("scrollY")
    page.click("#toggle")
    page.click('[href="#browse"]')
    assert page.evaluate("scrollY") == pytest.approx(top, abs=1)
    browser.expect(page.locator("[name=pick]:focus")).to_be_in_viewport()


@pytest.fixture
def four_groups(page, journey):
    _, post, _, _, _, folder, previous = journey
    url, revision = start(post)
    for path in (previous, previous / "one", previous / "two", folder):
        path.mkdir(exist_ok=True)
        if path != folder:
            (path / "blue.png").write_bytes((folder / "blue.png").read_bytes())
        revision = post(
            url,
            action="add",
            revision=revision,
            kind="local_directory",
            path=str(path),
            pick="blue.png",
        ).json["revision"]
    page.goto(url)
    for path in (previous, folder):
        page.fill("#path", str(path))
        page.press("#path", "Enter")
        browser.expect(page.locator("#location")).to_have_text(f"Local · {path}")
    page.click("#list")
    page.wait_for_selector("[name=pick]")
    return folder, previous


@pytest.mark.parametrize("move", ["Up", "Back", "path"])
def test_pending_navigation(page, four_groups, move):
    folder, previous = four_groups
    page.set_viewport_size({"width": 768, "height": 1024})
    held = []
    page.route("**/draft/*", held.append, times=1)
    page.check('[value="green.png"]')
    page.check('[value="red.png"]')
    destination = {"Up": folder.parent, "Back": previous, "path": previous / "one"}[
        move
    ]
    if move == "path":
        page.fill("#path", str(destination))
        page.press("#path", "Enter")
    else:
        page.get_by_role("button", name=move, exact=True).click()
    browser.expect(page.locator("#busy")).to_contain_text("Waiting")
    assert page.is_disabled("#back") and page.is_disabled("#path")
    page.eval_on_selector("#open", "form => form.requestSubmit()")
    held[0].continue_()
    location = page.locator("#location")
    browser.expect(location).to_have_text(f"Local · {destination}")
    browser.expect(location).to_be_focused()
    assert page.locator("[data-photo]").count() == 6
    assert page.inner_text("#status").startswith("Draft saved")
    if move == "Back":
        assert page.is_disabled("#back")
    else:
        page.route("**/draft/*", lambda route: route.abort(), times=1)
        page.click("#back")
        browser.expect(page.locator("#reason")).to_contain_text("Check the connection")
        assert location.inner_text() == f"Local · {destination}"
        page.click("#retry")
        browser.expect(location).to_have_text(f"Local · {folder}")


def hold_actions(page, *actions):
    held = []
    browses = []

    def delay(route):
        body = route.request.post_data_buffer or b""
        if b"\r\n\r\nbrowse\r\n" in body:
            browses.append(route)
        if (
            len(held) < len(actions)
            and b"\r\n\r\n" + actions[len(held)] + b"\r\n" in body
        ):
            held.append(route)
        else:
            route.continue_()

    page.route("**/draft/*", delay)
    return held, browses


def test_navigation_during_overlap(page, journey):
    _, post, _, _, _, folder, _ = journey
    url, revision = start(post)
    post(
        url,
        action="add",
        revision=revision,
        kind="local_directory",
        path=str(folder),
        scope="direct",
    )
    page.goto(url)
    page.fill("#path", str(folder))
    page.press("#path", "Enter")
    held, _ = hold_actions(page, b"compare")
    page.select_option("#scope", "recursive")
    page.click("#add-folder")
    browser.expect(page.locator("#busy")).to_contain_text("Checking overlap")
    page.click("[data-root]")
    browser.expect(page.locator("#busy")).to_contain_text("Waiting for overlap")
    held[0].continue_()
    browser.expect(page.locator("#error")).to_be_focused()
    assert "Folder unchanged" in page.inner_text("#reason")
    assert page.inner_text("#problem") == "Review overlap"
    assert page.locator("#choices article").count() == 2
    assert page.is_disabled("#back")
    page.click("#problem")
    page.click('[value="narrower"]')
    browser.expect(page.locator("#choices article")).to_have_count(1)
    assert page.inner_text("#location") == f"Local · {folder}"
    assert page.locator("#choices article").get_attribute("data-recursive") == "0"


def interrupt_check(page, held, name):
    page.get_by_text("Checking overlap…").wait_for()
    page.fill("#name", name)
    held[-1].abort()
    page.get_by_text("Saving…", exact=True).wait_for()
    browser.expect(page.locator("#reason")).to_be_in_viewport(ratio=1)
    detail = page.inner_text("#reason")
    held[-1].continue_()
    browser.expect(page.locator("#status")).to_contain_text("Draft saved")
    browser.expect(page.locator("#busy")).to_be_empty()
    assert "Folder unchanged" in detail and "Overlap check failed" in detail
    assert "Overlap check failed" not in page.inner_text("#reason")


def test_interrupted_navigation(page, four_groups):
    folder, previous = four_groups
    page.set_viewport_size({"width": 768, "height": 800})
    held, browses = hold_actions(page, b"compare", b"compare", b"settings")
    page.check('[value="green.png"]')
    page.get_by_text("Checking overlap…").wait_for()
    page.get_by_role("button", name="Up", exact=True).click()
    page.get_by_text("Waiting for overlap check to open folder…").wait_for()
    page.check('[value="red.png"]')
    held[0].abort()
    browser.expect(page.locator("[data-photo]")).to_have_count(6)
    interrupt_check(page, held, "Coast")
    assert not browses
    assert page.inner_text("#location") == f"Local · {folder}"
    assert page.inner_text("#status").startswith("Draft saved")
    assert page.is_hidden("#retry")
    browser.expect(page.locator("#reason")).to_be_in_viewport(ratio=1)
    browser.expect(page.locator("#error")).to_be_focused()
    assert "open the folder again" in page.inner_text("#reason")
    page.click("#back")
    browser.expect(page.locator("#location")).to_have_text(f"Local · {previous}")
    assert page.is_hidden("#error") and page.is_disabled("#back")
    page.reload()
    assert page.locator("[data-photo]").count() == 6
    assert page.input_value("#name") == "Coast"


def test_unavailable_navigation(page, four_groups):
    folder, network = four_groups
    page.select_option("#kind", "mounted_directory")
    page.fill("#path", str(network))
    held, browses = hold_actions(page, b"add", b"browse", b"compare", b"settings")
    page.check('[value="green.png"]')
    page.press("#path", "Enter")
    page.get_by_text("Waiting for draft changes to open folder…").wait_for()
    held[0].continue_()
    page.get_by_text("Opening folder…").wait_for()
    page.fill("#name", "Island")
    held[1].continue_()
    page.get_by_text("Checking overlap…").wait_for()
    assert page.is_disabled("#retry")
    interrupt_check(page, held, "Islands")
    assert page.inner_text("#location") == f"Local · {folder}"
    assert len(browses) == 1
    browser.expect(page.locator("#error")).to_be_focused()
    browser.expect(page.locator("#retry")).to_be_in_viewport(ratio=1)
    assert "Folder unchanged. Folder unavailable" in page.inner_text("#reason")
    page.fill("#path", str(folder))
    page.click("#retry")
    browser.expect(page.locator("#error")).to_be_focused()
    assert len(browses) == 2
    assert str(network).encode() in browses[-1].request.post_data_buffer
    page.reload()
    assert page.input_value("#name") == "Islands"
    assert page.locator("[data-photo]").count() == 5
