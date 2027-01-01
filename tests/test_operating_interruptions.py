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


def select(worker, mode):
    set_temporary_override(worker.database, mode, 1)
    worker._tick(lambda: 15)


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


@pytest.fixture
def warning_page(browser):
    import json
    from types import SimpleNamespace

    from test_canvas_video_browser import cdp

    from postcardscene.graphics.chromium.administration import (
        _SHELL,
    )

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

    return owner, evaluate


def test_fullscreen_preview_preserves_focused_draft(warning_page):
    from postcardscene.graphics.chromium.administration import AdministrationBrowser

    owner, evaluate = warning_page

    def policy(at):
        owner._page.visit.allow_video = not at
        AdministrationBrowser.operating_policy(owner, lambda: False)

    policy(None)
    evaluate("""const field=editor.activeElement;
        field.style.marginTop='150vh';
        field.scrollIntoView({block:'end'});
        field.setSelectionRange(1,4,'backward')""")
    policy(12345)
    assert evaluate("""editor.activeElement===field && field.selectionStart===1 &&
        field.selectionEnd===4 && field.selectionDirection==='backward' &&
        field.getBoundingClientRect().bottom<=editor.defaultView.innerHeight""")
    policy(None)
    for attempt in range(2):
        evaluate("editor.querySelector('video').requestFullscreen()")
        if not attempt:
            assert evaluate("document.fullscreenElement.tagName") == "IFRAME"
        policy(12345)
        wait_for(
            lambda: (
                evaluate("""!document.fullscreenElement && editor.activeElement.value==='draft'
            """)
            )
        )
    policy(None)


@pytest.fixture
def held_poll(setup, monkeypatch):
    from postcardscene import playback_client

    host, local, admin = setup
    monkeypatch.setattr(playback_client, "SOCKET_PATH", host.playback_listener.path)
    release = Event()
    poll = admin.poll

    def hold(cancelled):
        poll(cancelled)
        assert release.wait(5)

    admin.poll = hold
    try:
        yield release
    finally:
        release.set()


def test_revoked_visit_status_before_teardown(setup, held_poll):
    from test_local_setup import confirm

    from postcardscene import playback_client
    from postcardscene.graphics.control_protocol import TrustedAction

    host, local, admin = setup
    confirm(host, local, TrustedAction.SETUP)
    wait_for(lambda: local.live)
    assert playback_client.read_status().code == "setup"
    monitor = host.output_monitor
    ready = monitor.status
    monitor.status = type(ready)()
    absent = playback_client.read_status()
    monitor.status = ready
    recovered = playback_client.read_status()
    assert not admin.closed.is_set()
    for sample in (absent, recovered):
        assert sample.code == "waiting" and sample.phase not in ("ready",), (
            absent,
            recovered,
        )
    retiring = []
    admin.retiring = lambda: retiring.append(playback_client.read_status().code)
    held_poll.set()
    assert admin.closed.wait(2)
    assert retiring == ["waiting"]
