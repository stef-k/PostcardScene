"""Real SIGTERM ordering at the trusted Canvas reveal transport boundary."""

import signal
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event, main_thread
from time import monotonic

import pytest
from test_canvas_video_browser import browser as browser
from test_canvas_video_browser import composition as video_composition
from test_static_canvas import repeated_pair, screenshot, single_image

from postcardscene.graphics.chromium import ChromiumError, Failure
from postcardscene.runtime import Lifecycle, RuntimeHost, cli
from postcardscene.runtime.playback import JOIN_SECONDS, PlaybackWorker
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import set_display_power_settings


def _intercept_reveal(controller, patch, cut, sample, checkpoint, sent):
    publish = controller.publish_frame

    def observe(url, publication, **kwargs):
        page = controller._control
        evaluate_page, send = page.evaluate, page.connection.send

        def record_send(message):
            if "postcardPublish?." in message:
                sent.append(message)
            return send(message)

        def stop_after_precheck(*args):
            value = check(*args)
            patch.setattr(page, "_check", check)
            checkpoint()
            return value

        def stop_before_reply(*args):
            assert len(sent) == 1
            patch.setattr(page, "_receive", receive)
            checkpoint()
            return receive(*args)

        def evaluate_reveal(expression, *args, **options):
            if "postcardPublish?." not in expression:
                return evaluate_page(expression, *args, **options)
            if cut != "before_fence":
                sample()
            # PageControl.evaluate is now running after the final frame
            # prechecks. Pause after the first transport check or after send.
            if cut == "before_send":
                patch.setattr(page, "_check", stop_after_precheck)
            elif cut == "in_flight":
                patch.setattr(page, "_receive", stop_before_reply)
            value = evaluate_page(expression, *args, **options)
            if cut == "acknowledged":
                assert value is True
                checkpoint()
            return value

        def authorize():
            publication.authorize()
            sample()
            checkpoint()

        check, receive = page._check, page._receive
        patch.setattr(page, "evaluate", evaluate_reveal)
        patch.setattr(page.connection, "send", record_send)
        if cut == "before_fence":
            return publish(url, replace(publication, authorize=authorize), **kwargs)
        return publish(url, publication, **kwargs)

    patch.setattr(controller, "publish_frame", observe)


@pytest.mark.parametrize(
    ("kind", "cut"),
    [
        ("single", "before_send"),
        ("pair", "before_send"),
        ("paused_video", "before_send"),
        ("single", "before_fence"),
        ("single", "acknowledged"),
        ("single", "in_flight"),
    ],
)
def test_sigterm_orders_held_restore_against_reveal_dispatch(
    catalog, browser, monkeypatch, kind, cut
):
    controller, surfaces, urls = browser
    if kind == "paused_video":
        db, policy, _ = video_composition(catalog, media="video")
    elif kind == "pair":
        db, policy = repeated_pair(catalog)
    else:
        db, policy = single_image(catalog)
    set_display_power_settings(db, "auto", 5, 300)
    host = RuntimeHost()
    worker = host.playback_worker = PlaybackWorker.for_surfaces(
        db, policy, surfaces, host.stop_event
    )
    state = worker._machine
    now = [0.0]
    state.clock = state.static.exposure.clock = lambda: now[0]
    state.updated = now[0]
    state.paused = True
    first = worker.submit("next")

    at_cut, release = Event(), Event()
    held, frames, sent, launches = [], [], [], []
    prepared = []
    tick, start, stop = state.tick, controller._start, controller.stop

    def restore(cancelled):
        if not held:
            assert first.result(timeout=0) == Outcome.OK
            held.append((state.current, state.planner._cursor))
            assert screenshot(controller).getbbox() is not None
            initial_process = controller._process
            state.clear(retire_owner=True)
            assert initial_process.exited() and surfaces.active == "none"
            now[0] = 60
        return tick(cancelled)

    def sample():
        frames.append(screenshot(controller).getbbox() is None)

    def checkpoint():
        prepared.append((controller._process, controller._control))
        at_cut.set()
        assert release.wait(JOIN_SECONDS + 1)

    def observe_start(deadline):
        if controller._process is None:
            launches.append(host.stop_event.is_set())
        start(deadline)

    def observe_stop():
        if at_cut.is_set() and controller._control is not None:
            if cut == "in_flight":
                raise ChromiumError(Failure.CLEANUP_FAILED)
            sample()
        stop()

    def send_sigterm():
        try:
            assert at_cut.wait(JOIN_SECONDS)
            requested_at = monotonic()
            signal.pthread_kill(main_thread().ident, signal.SIGTERM)
            assert host.stop_event.wait(JOIN_SECONDS), "Stop blocked on reveal I/O"
            return requested_at
        finally:
            release.set()
            # Also unwind the CLI if a test assertion failed before sending SIGTERM.
            if not at_cut.is_set():
                host.request_shutdown()

    monkeypatch.setattr(cli, "RuntimeHost", lambda *args: host)
    monkeypatch.setattr(
        cli,
        "load_runtime_config",
        lambda: {"DATABASE_PATH": db.path, "MEDIA_ALLOWED_ROOTS": []},
    )
    monkeypatch.setattr(state, "tick", restore)
    monkeypatch.setattr(controller, "_start", observe_start)
    _intercept_reveal(controller, monkeypatch, cut, sample, checkpoint, sent)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(controller, "stop", observe_stop)
        request = pool.submit(send_sigterm)
        exit_code = cli.main()
        finished_at = monotonic()
        assert finished_at - request.result() < JOIN_SECONDS
    assert not worker.thread.is_alive()
    assert (state.planner.history, state.planner._cursor) == ((held[0][0],), held[0][1])
    assert state.paused and state.static.exposure.since == 0
    assert launches == [False, False] and len(urls) == 2

    assert frames[0] is True
    if cut in ("before_send", "before_fence"):
        assert not sent and frames == [True, True]
    else:
        assert len(sent) == 1
        if cut == "acknowledged":
            assert frames == [True, False]
    if cut == "in_flight":
        assert exit_code == 1 and host.status.state == Lifecycle.ERROR
        assert worker.failure == "cleanup_failed"
        assert worker.failure_primary_reason == "cancelled"
        assert surfaces.active == "trusted_image"
        assert (controller._process, controller._control) == prepared[0]
        assert not controller._process.exited()
    else:
        assert exit_code == 0 and host.status.state == Lifecycle.STOPPED
        assert surfaces.active == "none" and controller._process is None
        assert prepared[0][0].exited()
