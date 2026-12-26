"""Opt-in real setup journeys on the isolated software appliance."""

from threading import Event

import pytest
from PIL import Image
from test_administration_browser import appliance as appliance
from test_administration_browser import confirm
from test_administration_browser import seat as seat
from test_canvas_video_browser import wait_for

from postcardscene.graphics.chromium import Failure
from postcardscene.settings import get_playback_settings


def enter(appliance, monkeypatch):
    host, local, _, _ = appliance
    confirm(appliance, "setup")
    wait_for(
        lambda: local.browser.profile.process and not host.controls.covered.is_set(), 10
    )
    page = local.browser._page
    inspect = page.inspect
    visit = local.visit

    def step(condition, action=""):
        # Dispatch on the one page owner, never race its private pipe.
        done = Event()
        expression = """(() => {
            const d = document.querySelector("iframe").contentDocument;
            if (!d || d.readyState !== "complete") return false;
            const q = s => d.querySelector(s), v = q("video");
            if (!(CONDITION)) return false;
            ACTION
            return true;
        })()""".replace("CONDITION", condition).replace("ACTION", action)

        def advance(deadline):
            inspect(deadline)
            if not done.is_set() and page.evaluate(
                expression, deadline, Failure.CDP_FAILED, True
            ):
                done.set()

        monkeypatch.setattr(page, "inspect", advance)
        assert done.wait(8), (condition, visit.live, visit.outcome)
        monkeypatch.setattr(page, "inspect", inspect)

    step(
        'q("#username")',
        """
        q("#username").value = "admin";
        q("#password").value = "sources test password";
        q("#password").form.requestSubmit();
    """,
    )
    step('q("#photos-title")', """q('a[href="/local/presentations"]').click();""")
    return step


def create(step):
    step('q("#create")', 'q("#create").click();')
    step('q("[data-root]") && !q("#theme-toggle").hidden', 'q("[data-root]").click();')
    step('q("#add-folder")')


def test_shared_save_and_separate_show(appliance, catalog, monkeypatch):
    host, local, _, _ = appliance
    db, _, root, _ = catalog
    Image.new("RGB", (200, 150), "red").save(root / "frame.jpg")
    player = host.playback_worker
    initial = get_playback_settings(db).active_sequence_id
    step = enter(appliance, monkeypatch)
    create(step)
    step(
        'q("#name")',
        """
        q("#name").value = "Holiday";
        q("#name").dispatchEvent(new Event("input", {bubbles:true}));
    """,
    )
    step(
        'q("#status").textContent.startsWith("Draft saved") && !q("#add-folder").disabled',
        'q("#add-folder").click();',
    )
    step('!q("#preview").disabled', 'q("#preview").click();')
    step(
        'q("#result img")?.naturalWidth && !q("#save").disabled', 'q("#save").click();'
    )
    step('q("[data-outcome]")?.textContent.includes("Saved inactive")')
    assert get_playback_settings(db).active_sequence_id == initial
    confirm(appliance, "return")
    wait_for(lambda: player.status.state == "playing" and not local.held, 10)
    assert player.status.sequence_id == initial
    step = enter(appliance, monkeypatch)
    step(
        """q('a[aria-label^="Review Holiday"]')""",
        """q('a[aria-label^="Review Holiday"]').click();""",
    )
    visit = local.visit
    step('q("button[name=confirm]")', 'q("button[name=confirm]").click();')
    wait_for(lambda: visit.outcome == "committed", 10)
    selected = get_playback_settings(db).active_sequence_id
    assert selected and selected != initial
    wait_for(lambda: player.status.state == "playing" and not local.held, 15)
    assert player.status.sequence_id == selected


@pytest.mark.parametrize("reason", ["return", "reset", "logout"])
def test_preview_retirement(appliance, catalog, sources_ui, reason, monkeypatch):
    from test_presentations import field

    from postcardscene.accounts import set_password

    host, local, _, _ = appliance
    step = enter(appliance, monkeypatch)
    create(step)
    visit = local.visit
    step('q("[data-video]")', 'q("[data-video]").click();')
    step("v.muted && v.currentTime > 0 && !v.paused", "v.currentTime = 2.5;")
    step("v.currentTime >= 2.5 && !v.seeking", "v.currentTime = 0.1;")
    step("v.currentTime < 1 && !v.seeking", 'q("[data-stop]").click();')
    step(
        "v.paused && !v.hasAttribute('src') && v.readyState === 0",
        'q("[data-video]").click();',
    )
    step("!v.paused && v.muted && v.currentTime > 0", "v.muted = false;")
    step("!v.muted && !v.paused && v.currentTime > 0.25")
    if reason == "return":
        confirm(appliance, "return")
        wait_for(
            lambda: not local.held and host.playback_worker.status.state == "playing",
            10,
        )
        assert not visit.live and not local.browser.profile.path
        return
    if reason == "reset":
        set_password(catalog[0], "admin", "replacement test password", initial=False)
    else:
        remote = sources_ui[1]
        assert (
            remote.post(
                "/logout", data={"csrf_token": field(remote.get("/"), "csrf_token")}
            ).status_code
            == 302
        )
    step('q("#login-title") && !v')
    assert visit.live and local.held and local.visit is visit
