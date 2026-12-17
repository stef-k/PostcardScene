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
        tab = chrome.new_page(
            base_url=base, has_touch=True, viewport={"width": 320, "height": 800}
        )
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


def rapid_checks(page):
    # Both events reach the editor before the first fetch can resolve.
    page.evaluate("""() => {
        for (const name of ['green.png', 'red.png'])
            document.querySelector('[name=pick][value="' + name + '"]').click();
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
        rapid_checks(page)
        page.wait_for_selector("#retry")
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
    rapid_checks(page)
    page.wait_for_selector("#reload")
    assert page.is_hidden("#retry") and page.is_disabled("#preview")
    assert page.locator("[name=pick]:checked").count() == 2
    page.reload()
    if failure == "deleted":
        page.get_by_text("Draft changed or missing.", exact=False).wait_for()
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
    page.get_by_text("Draft changed or missing.", exact=False).wait_for()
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


def test_video_stop(page, journey, monkeypatch):
    import shutil
    import subprocess

    from postcardscene.settings import set_video_budget
    from postcardscene.web import video_preview

    if not shutil.which("ffmpeg"):
        pytest.skip("Generating browser motion requires ffmpeg")
    monkeypatch.setattr(
        video_preview.configuration, "video_approved", lambda mode: True
    )
    url, _ = preview(journey[1], draft(journey[5]))
    page.set_viewport_size(dict(width=1280, height=800))
    set_video_budget(journey[2], 64)
    page.goto(url)
    page.get_by_text("64 MiB is retired", exact=False).wait_for()
    assert not page.locator("[data-video]").count()
    set_video_budget(journey[2], 128)
    page.fill("#name", "Recovered")
    page.locator("[data-video]").wait_for()
    clip = subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=d=3",
            "-c:v",
            "libvpx",
            "-f",
            "webm",
            "-",
        ]
    )
    identity = page.eval_on_selector(
        "[data-video]", "w => JSON.parse(w.dataset.policy).identity"
    )
    requests = []

    def video(route):
        requests.append(route.request.url)
        route.fulfill(
            body=clip,
            content_type="application/octet-stream",
            headers={
                "X-Preview-Policy": identity,
                "X-Preview-Size": str(len(clip)),
                "X-Preview-Format": "webm",
            },
        )

    page.route("**/presentations/video", video)
    button = page.locator("[data-video]")
    button.press("Enter")
    page.get_by_text("Playing muted.").wait_for()
    page.set_viewport_size(dict(width=375, height=800))
    page.wait_for_timeout(150)
    assert button.is_visible()
    button.tap()
    assert not page.locator("video").count()

    page.evaluate("""() => {
        const original = window.fetch;
        window.fetch = async (...args) => {
            const response = await original(...args);
            await new Promise(resolve => setTimeout(resolve, 400));
            return response;
        };
    }""")
    old = button.element_handle()
    page.fill("#name", "Renamed")
    button.press("Enter")
    button.press("Space")
    page.wait_for_function("old => !old.isConnected", arg=old)
    assert button.evaluate("b => document.activeElement === b")
    assert page.get_by_text("Preview stopped.").is_visible()
    assert len(requests) == 1 and not page.locator("video").count()

    set_video_budget(journey[2], 256)
    page.fill("#name", "Changed budget")
    button.press("Enter")
    page.get_by_text("Selection or budget changed.", exact=False).wait_for()
    assert len(requests) == 1
