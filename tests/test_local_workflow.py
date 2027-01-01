"""Opt-in real setup journeys on the isolated software appliance."""

from threading import Event

import pytest
from PIL import Image
from test_administration_browser import appliance as appliance
from test_administration_browser import confirm
from test_administration_browser import seat as seat
from test_canvas_video_browser import wait_for
from test_saved_configuration import shared as shared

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


@pytest.mark.parametrize("appliance", ["idle", "playing"], indirect=True)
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
    if initial:
        confirm(appliance, "return")
        wait_for(lambda: player.status.state == "playing" and not local.held, 10)
        assert player.status.sequence_id == initial
        step = enter(appliance, monkeypatch)
        step(
            """q('a[aria-label^="Review Holiday"]')""",
            """q('a[aria-label^="Review Holiday"]').click();""",
        )
    else:
        # The first review may still show Preparing photos. Use Check again
        # after the runtime's first requested scan.
        from sqlalchemy import select

        from postcardscene.catalog import MediaCatalogState

        def prepared():
            with db.transaction() as session:
                states = list(session.scalars(select(MediaCatalogState)))
                return states and not any(state.refresh_pending for state in states)

        wait_for(prepared)
        step('q("main a.btn")', 'q("main a.btn").click();')
    visit = local.visit
    step('q("button[name=confirm]")', 'q("button[name=confirm]").click();')
    wait_for(lambda: visit.outcome == "committed", 10)
    selected = get_playback_settings(db).active_sequence_id
    assert selected and selected != initial
    wait_for(lambda: player.status.state == "playing" and not local.held, 15)
    assert player.status.sequence_id == selected


@pytest.mark.parametrize("reason", ["return", "reset", "logout", "sleep", "expiry"])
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
    if reason == "sleep":
        from postcardscene.operating_schedule import replace_operating_schedule

        replace_operating_schedule(catalog[0], True, ())
        host.schedule_worker._tick(lambda: 15)
        step("v.paused && v.muted")
        assert visit.live and local.held
        confirm(appliance, "return")
        wait_for(lambda: host.playback_worker.status.output_suppressed, 10)
        assert host.playback_worker.status.output_suppressed
        assert not visit.live and not local.browser.profile.path
        return
    if reason in ("return", "expiry"):
        if reason == "expiry":
            visit.deadline -= 871
            wait_for(lambda: host.controls._sent.warning)
            visit.deadline -= 30
        else:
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


def test_advanced_and_remote_selection(
    shared, appliance, sources_ui, catalog, monkeypatch
):
    from test_guided_photos import direct
    from test_presentations import field

    host, local, _, _ = appliance
    db = catalog[0]
    direct(catalog)
    step = enter(appliance, monkeypatch)
    visit = local.visit
    step('q("#drafts")', """q('a[href="/local/settings"]').click();""")
    step(
        'q("#active_sequence_id")',
        """
        const choice = q("#active_sequence_id");
        choice.selectedIndex = 0;
        choice.form.requestSubmit();
    """,
    )
    step(
        'd.body.innerText.includes("Active selection saved.")',
        """q('a[href="/local/presentations"]').click();""",
    )
    assert get_playback_settings(db).active_sequence_id is None and visit.live
    step(
        """q('a[aria-label^="Review Album"]')""",
        """q('a[aria-label^="Review Album"]').click();""",
    )
    step('q("button[name=confirm]")')
    remote = sources_ui[1]
    path = f"/presentations/{shared[0]}"
    review = remote.get(path)
    fields = {name: field(review, name) for name in ("csrf_token", "confirm")}
    assert remote.post(path, data=fields).status_code == 302
    assert visit.live and get_playback_settings(db).active_sequence_id == shared[0]
    step('q("button[name=confirm]")', 'q("button[name=confirm]").click();')
    step('q("main [role=alert]") && !q("button[name=confirm]")')
    assert visit.live and not visit.outcome
    confirm(appliance, "return")
    wait_for(
        lambda: not local.held and host.playback_worker.status.state == "playing", 10
    )
    assert host.playback_worker.status.sequence_id == shared[0]


def test_resume_acknowledged_draft_after_return(appliance, sources_ui, monkeypatch):
    from test_presentations import field

    step = enter(appliance, monkeypatch)
    create(step)
    step(
        'q("#name")',
        """
        q("#name").value = "Saved before Return";
        q("#name").dispatchEvent(new Event("input", {bubbles:true}));
        q('a[href="/local/settings"]').click();
    """,
    )
    step('q("#departure")?.open', 'q("#departure button[value=stay]").click();')
    step('q("#status").textContent.startsWith("Draft saved")')
    confirm(appliance, "return")
    wait_for(lambda: not appliance[1].held, 10)
    remote = sources_ui[1]
    manager = remote.get("/presentations")
    assert "Saved before Return" in manager.text
    data = {name: field(manager, name) for name in ("id", "revision", "csrf_token")}
    assert (
        remote.post(
            "/presentations", data=dict(data, action="rename", name="Remote change")
        ).status_code
        == 302
    )
    step = enter(appliance, monkeypatch)
    step(
        """q('a[aria-label^="Resume Remote change"]')""",
        """q('a[aria-label^="Resume Remote change"]').click();""",
    )
    step('q("#name")?.value === "Remote change"')


@pytest.mark.parametrize("appliance", ["idle"], indirect=True)
def test_edit_across_sleep_and_inactivity(appliance, monkeypatch):
    from time import monotonic

    from postcardscene.graphics.chromium import administration
    from postcardscene.operating_schedule import (
        replace_operating_schedule,
        set_temporary_override,
    )
    from postcardscene.runtime import local_visit

    host, local, keys, _ = appliance
    worker = host.schedule_worker
    step = enter(appliance, monkeypatch)
    step("q(\"a[href='/local/settings']\")", "q(\"a[href='/local/settings']\").click()")
    step(
        'q("#timezone")',
        """const f=q("#timezone");f.focus();f.value="Unsaved";f.setSelectionRange(1,4)""",
    )
    focused = 'd.activeElement===q("#timezone") && d.activeElement.value==="Unsaved" && d.activeElement.selectionStart===1 && d.activeElement.selectionEnd===4'
    visit = local.visit
    offset = 0

    def clock():
        return monotonic() + offset

    monkeypatch.setattr(local_visit, "monotonic", clock)
    monkeypatch.setattr(administration, "monotonic", clock)
    replace_operating_schedule(worker.database, True, ())
    for i in range(2):
        if i:
            set_temporary_override(worker.database, "sleep", 10)
        worker._tick(lambda: 15)
        assert worker.status.deferred
        before = visit.deadline
        offset += 500
        wait_for(lambda: clock() - local.browser._page.last_poll < 1)
        keys("-s", "100", "-k", "F2")
        wait_for(lambda: visit.deadline > before + 490)
        step(focused)
    renewed = visit.deadline
    with monkeypatch.context() as broken:
        broken.setattr(worker, "_decision", lambda: 1 / 0)
        worker._tick(lambda: 15)
        assert worker.status.state == "degraded"
        step(
            focused,
            'd.activeElement.dispatchEvent(new KeyboardEvent("keydown",{bubbles:true}))',
        )
    set_temporary_override(worker.database, "screensaver", 10)
    worker._tick(lambda: 15)
    assert (
        worker._decision()[1].mode == "screensaver"
        and worker.status.desired_mode == "screensaver"
    )
    step(focused)
    assert visit.deadline == renewed
    offset += 901
    wait_for(lambda: not local.held and host.playback_worker.status.scheduled_saver, 12)
    assert not visit.live
