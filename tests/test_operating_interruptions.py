"""Interleave policy changes at actual panel and presentation boundaries."""

from threading import Event
from time import monotonic_ns

import pytest
from test_canvas_video_browser import browser as browser
from test_local_setup import setup as setup
from test_runtime_schedule import (
    configured as configured,
)
from test_runtime_schedule import (
    endpoints as endpoints,
)
from test_runtime_schedule import (
    managed_configuration as managed_configuration,
)
from test_runtime_schedule import (
    scheduled_host as scheduled_host,
)
from test_runtime_schedule import (
    wait_for,
)

from postcardscene.graphics.chromium import BrowserContext
from postcardscene.operating_schedule import set_temporary_override
from postcardscene.power import Kind, PowerResult, Reason, Status
from postcardscene.runtime import operating_target


def select(worker, mode):
    set_temporary_override(worker.database, mode, 1)
    worker._tick(lambda: 15)


@pytest.mark.parametrize("withdraw", ["timeout", "unknown", "replacement", "failed"])
def test_dispatch_requires_same_live_grant(
    setup, scheduled_host, monkeypatch, withdraw
):
    host, local, admin = setup
    _, signal = scheduled_host
    worker = host.schedule_worker
    grant = local.maintenance
    worker.maintenance = grant
    select(worker, "sleep")
    assert grant.reserve(monotonic_ns())
    signal.calls.clear()
    pending, release, done = Event(), Event(), Event()

    def delayed(cancelled):
        pending.set()
        assert release.wait(3)
        if not cancelled():
            signal.calls.append("sent")
        done.set()
        return PowerResult(Kind.SIGNAL, Status.DEGRADED, Reason.UNAVAILABLE)

    monkeypatch.setattr(signal, "request_on", delayed)
    with monkeypatch.context() as short:
        short.setattr(operating_target, "PANEL_WAIT_SECONDS", 0)
        worker._tick(lambda: 15)
        assert pending.wait(2)
        if withdraw == "timeout":
            grant.launch_until = 0
        elif withdraw == "unknown":
            short.setattr(worker, "_decision", lambda: 1 / 0)
            worker._tick(lambda: 15)
            assert host.panel_coordinator.status.operating_active
        elif withdraw == "replacement":
            select(worker, "sleep")
        release.set()
        assert done.wait(2)
    assert ("sent" in signal.calls) == (withdraw == "failed")
    worker._tick(lambda: 15)
    if withdraw == "failed":
        assert grant.failure == "failed"
        worker._tick(lambda: 15)
    if withdraw == "timeout":
        assert grant.failure == "timeout"
    assert not grant.until and not local.live and not admin.open.is_set()
    assert host.playback_worker.status.output_suppressed
    assert not host.panel_coordinator.status.operating_active


@pytest.mark.parametrize(
    "initial,final",
    [
        ("presentation", "screensaver"),
        ("screensaver", "presentation"),
        ("presentation", "sleep"),
        ("screensaver", "sleep"),
    ],
)
def test_wake_reversal_publishes_only_latest(
    setup, scheduled_host, endpoints, initial, final
):
    host, _, _ = setup
    _, signal = scheduled_host
    worker = host.schedule_worker
    select(worker, "sleep")
    endpoints.calls.clear()

    def reverse(method, cancelled):
        if method == "on":
            set_temporary_override(worker.database, final, 1)

    signal.hook = reverse
    select(worker, initial)
    assert host.playback_worker.status.output_suppressed
    worker._tick(lambda: 15)
    assert worker.status.applied_mode == final
    if final != "sleep":
        wait_for(lambda: host.playback_worker.status.state == "playing")
    publications = [
        action for _, action in endpoints.calls if action not in ("blank", "stop")
    ]
    assert (
        publications
        == {
            "sleep": [],
            "screensaver": ["saver"],
            "presentation": ["https://example.test/0"],
        }[final]
    )


def test_reverse_during_retirement_does_not_publish_saver(setup, endpoints):
    host, _, _ = setup
    worker = host.schedule_worker
    web = endpoints.browsers[BrowserContext.UNTRUSTED_WEB]

    def reverse():
        web.on_stop = lambda: None
        set_temporary_override(worker.database, "presentation", 1)

    web.on_stop = reverse
    endpoints.calls.clear()
    select(worker, "screensaver")
    assert not web.url and worker.status.state == "degraded"
    worker._tick(lambda: 15)
    wait_for(lambda: web.url)
    assert [
        action for _, action in endpoints.calls if action not in ("blank", "stop")
    ] == ["https://example.test/0"]


def test_status_fences_replaced_output_and_expired_awake_sample(setup, monkeypatch):
    from dataclasses import replace

    from postcardscene import playback_client

    host, _, _ = setup
    player = host.playback_worker
    worker = host.schedule_worker
    monkeypatch.setattr(playback_client, "SOCKET_PATH", host.playback_listener.path)
    assert playback_client.read_status().code == "playing"
    with player._condition:
        current = player.status
        player._status = replace(current, admission=object())
    assert playback_client.read_status().code == "waiting"
    with player._condition:
        player._status = replace(current, observed_ns=monotonic_ns() - 60_000_000_000)
    worker._tick(lambda: 15)
    assert playback_client.read_status().code == "stale"


def test_failed_saver_can_still_enter_setup_under_guard(setup, monkeypatch):
    from test_local_setup import confirm

    from postcardscene.graphics.control_protocol import TrustedAction
    from postcardscene.runtime.presentation import Outcome, PresentationError

    host, local, admin = setup

    def unavailable(*a, **kw):
        raise PresentationError(Outcome.UNAVAILABLE)

    monkeypatch.setattr(
        host.playback_worker._machine.presenter, "show_saver", unavailable
    )
    select(host.schedule_worker, "screensaver")
    wait_for(lambda: host.playback_worker.status.state == "degraded" and local.offer())
    confirm(host, local, TrustedAction.SETUP)
    assert admin.open.wait(2)
    assert not admin.visit.allow_video and not admin.web.url


def test_fullscreen_warning_preserves_focused_draft(browser):
    import json
    from types import SimpleNamespace

    from test_canvas_video_browser import cdp

    from postcardscene.graphics.chromium.administration import (
        _SHELL,
        AdministrationBrowser,
    )
    from postcardscene.runtime.schedule import ScheduleStatus

    controller, _, _ = browser
    controller.ensure_started(timeout_seconds=20)

    def evaluate(expression, *_):
        reply = cdp(
            controller,
            "Runtime.evaluate",
            dict(
                expression=expression,
                userGesture=True,
                returnByValue=True,
                awaitPromise=True,
            ),
        )
        assert "exceptionDetails" not in reply
        return reply["result"].get("value")

    shell = _SHELL.replace('src="/local/"', 'src="about:blank"')
    evaluate(f"document.open();document.write({json.dumps(shell)});document.close()")
    evaluate("""window.editor=document.querySelector('iframe').contentDocument;
        editor.body.innerHTML='<input value="draft"><video></video>';
        editor.querySelector('input').focus()""")
    owner = SimpleNamespace(
        _page=SimpleNamespace(
            evaluate=evaluate, visit=SimpleNamespace(allow_video=True)
        )
    )

    def policy(at):
        AdministrationBrowser.operating_policy(
            owner,
            ScheduleStatus(state="ready", desired_mode="presentation", sleep_at=at),
            0,
            lambda: False,
        )

    policy(None)
    for attempt in range(2):
        evaluate("editor.querySelector('video').requestFullscreen()")
        if not attempt:
            assert evaluate("document.fullscreenElement.tagName") == "IFRAME"
        policy(12345)
        wait_for(
            lambda: (
                evaluate("""!document.fullscreenElement && editor.activeElement.value==='draft' &&
            Boolean(document.elementFromPoint(10,10).closest('#notice'))""")
            )
        )
    policy(None)
    assert evaluate("document.querySelector('#notice').hidden")
