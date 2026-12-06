"""Real SIGTERM ordering at the trusted Canvas reveal transport boundary."""

import signal
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from threading import Event, get_ident, main_thread
from time import monotonic
from types import SimpleNamespace

import pytest
from test_canvas_video_browser import browser as browser
from test_canvas_video_browser import composition as video_composition
from test_canvas_video_browser import wait_for
from test_static_canvas import (
    action,
    machine_at,
    repeated_pair,
    screenshot,
    single_image,
)

from postcardscene.graphics.chromium import ChromiumError, Failure, _cdp
from postcardscene.graphics.chromium._errors import Deadline
from postcardscene.persistence import DatabaseError
from postcardscene.runtime import Lifecycle, RuntimeHost, cli
from postcardscene.runtime.playback import JOIN_SECONDS, PlaybackWorker
from postcardscene.runtime.playback_state import FAILURE_LIMIT
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import set_active_sequence, set_display_power_settings


@contextmanager
def _observe_page(controller, owner):
    # The production CDP socket may be blocked or have a reply pending. Inspect
    # the same target and loader from a separate connection, with no navigation.
    deadline = Deadline(1, None)
    process, page = owner
    with _cdp.connect_browser(controller._profile, process, deadline) as connection:
        observer = _cdp.PageControl(connection, process)
        observer._target = page._target
        result, _ = observer._call(
            "Target.attachToTarget",
            {"targetId": page._target, "flatten": True},
            deadline,
            Failure.CDP_FAILED,
        )
        observer._session = result["sessionId"]
        yield observer


def _snapshot(controller, owner):
    with _observe_page(controller, owner) as observer:
        _, page = owner
        deadline = Deadline(1, None)
        frame = observer._main_frame(deadline, Failure.CDP_FAILED)
        assert (frame["id"], frame["loaderId"]) == page._frame_document
        return screenshot(SimpleNamespace(_control=observer))


class SocketProbe:
    def __init__(self, socket, send):
        self.socket, self.send = socket, send

    def __getattr__(self, name):
        return getattr(self.socket, name)


class RevealCut:
    def __init__(self, controller, patch, cut):
        self.controller, self.patch, self.cut = controller, patch, cut
        self.at_cut, self.release = Event(), Event()
        self.contended = Event()
        self.prepared = None
        self.sent = []
        self.frames = []
        self.publish = controller.publish_frame
        patch.setattr(controller, "publish_frame", self.observe)

    def sample(self):
        frame = _snapshot(self.controller, self.prepared)
        if frame.getbbox() is None:
            self.frames.append("black")
        else:
            w, h = frame.size
            left = frame.getpixel((w // 4, h // 2))
            right = frame.getpixel((3 * w // 4, h // 2))
            self.frames.append("pair" if left[0] > 200 and right[2] > 200 else "media")

    def checkpoint(self):
        self.at_cut.set()
        assert self.release.wait(JOIN_SECONDS)

    def observe(self, url, publication, **kwargs):
        self.prepared = self.controller._process, self.controller._control
        page = self.prepared[1]
        connection = page.connection
        command, receive = connection.send_command, page._receive
        socket = connection.socket
        reveal = False

        def send(frame, flags):
            if not reveal:
                return socket.send(frame, flags)
            if self.cut == "before_write":
                self.checkpoint()  # After the transport deadline/cancellation check.
            sent = socket.send(frame, flags)
            self.sent.append((sent, len(frame)))
            return sent

        def send_command(wire, *args):
            nonlocal reveal
            reveal = "postcardPublish?." in wire
            try:
                if reveal and self.cut == "contended":
                    self.checkpoint()
                return command(wire, *args)
            finally:
                reveal = False

        def before_reply(*args):
            if self.sent:
                self.checkpoint()
            return receive(*args)

        def authorize(end):
            if self.cut == "before_authorization":
                self.checkpoint()
            publication.authorize(end)

        if self.cut == "contended":
            worker = get_ident()
            deadline_check = Deadline.check

            def check(deadline, *args, **options):
                if (
                    get_ident() == worker
                    and reveal
                    and connection.protocol_mutex.locked()
                ):
                    self.contended.set()
                return deadline_check(deadline, *args, **options)

            self.patch.setattr(Deadline, "check", check)
        self.patch.setattr(connection, "send_command", send_command)
        self.patch.setattr(connection, "socket", SocketProbe(socket, send))
        if self.cut == "uncertain_retirement":
            self.patch.setattr(page, "_receive", before_reply)
        return self.publish(url, replace(publication, authorize=authorize), **kwargs)

    def interrupt(self, host, finished, *, sleep):
        try:
            # Setup includes two real launches. The join budget starts with
            # the signal, not with media preparation for the experiment.
            assert self.at_cut.wait(15), host.playback_worker.status
            self.sample()
            if sleep:
                # Exercise the real schedule-to-playback admission seam while
                # the guarded operation owns the browser. The existing joined
                # schedule tests cover the later panel and wake decisions.
                suppressed = host.playback_worker.set_output_suppressed(True)
                assert not suppressed.done()
                assert host.playback_worker.local_snapshot()[2] is None
                self.release.set()
                assert suppressed.result(timeout=JOIN_SECONDS) == Outcome.OK
                assert self.prepared[0].exited()
                return self.request_stop(host)
            if self.cut == "contended":
                with self.prepared[1].connection.protocol_mutex:
                    self.release.set()
                    assert self.contended.wait(JOIN_SECONDS)
                    requested_at = self.request_stop(host)
                    assert finished.wait(JOIN_SECONDS), (
                        "Host teardown waited on the protocol mutex"
                    )
                    return requested_at
            return self.request_stop(host)
        finally:
            self.release.set()
            if not host.stop_event.is_set():
                # Unwind the CLI even if setup or a checkpoint assertion failed.
                host.request_shutdown()

    @staticmethod
    def request_stop(host):
        requested_at = monotonic()
        signal.pthread_kill(main_thread().ident, signal.SIGTERM)
        assert host.stop_event.wait(0.5), "Stop blocked on reveal I/O"
        assert host.playback_worker.submit("next").result(timeout=0) == Outcome.REJECTED
        return requested_at


def _restore_held(state, controller, surfaces, first, now):
    tick = state.tick
    held = []

    def restore(cancelled):
        if not held:
            assert first.result(timeout=0) == Outcome.OK
            held.append((state.planner.history, state.planner._cursor, state.current))
            wait_for(lambda: screenshot(controller).getbbox())
            initial_process = controller._process
            state.clear(retire_owner=True)
            assert initial_process.exited() and surfaces.active == "none"
            now[0] = 60
        return tick(cancelled)

    return restore, held


@pytest.mark.parametrize(
    ("kind", "cut", "sleep"),
    [
        (kind, cut, False)
        for kind in ("single", "pair", "paused_video")
        for cut in ("before_authorization", "before_write")
    ]
    + [
        ("single", "contended", False),
        ("paused_video", "uncertain_retirement", False),
        ("pair", "before_authorization", True),
        ("pair", "before_write", True),
    ],
)
def test_shutdown_and_sleep_order_held_restore_against_authorization(
    catalog, browser, monkeypatch, kind, cut, sleep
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
    restore, held = _restore_held(
        state, controller, surfaces, worker.submit("next"), now
    )
    seam = RevealCut(controller, monkeypatch, cut)
    stop, finished = controller.stop, Event()
    start = controller._start
    launches = []

    def observe_start(deadline):
        if controller._process is None:
            launches.append(host.stop_event.is_set())
        start(deadline)

    def observe_stop():
        if seam.at_cut.is_set() and controller._control is not None:
            assert (controller._process, controller._control) == seam.prepared
            assert state.static.exposure.since == 0
            if cut == "uncertain_retirement":
                raise ChromiumError(Failure.CLEANUP_FAILED)
            seam.sample()
        stop()

    monkeypatch.setattr(cli, "RuntimeHost", lambda *args: host)
    monkeypatch.setattr(
        cli,
        "load_runtime_config",
        lambda: {"DATABASE_PATH": db.path, "MEDIA_ALLOWED_ROOTS": []},
    )
    monkeypatch.setattr(state, "tick", restore)
    monkeypatch.setattr(controller, "_start", observe_start)
    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(controller, "stop", observe_stop)
        request = pool.submit(seam.interrupt, host, finished, sleep=sleep)
        exit_code = cli.main()
        finished_at = monotonic()
        finished.set()
        assert finished_at - request.result() < JOIN_SECONDS

    assert not worker.thread.is_alive()
    assert (state.planner.history, state.planner._cursor) == held[0][:2]
    assert len(held[0][0]) == 1 and held[0][0][0] == held[0][2]
    assert state.paused and state.suppressed is sleep
    assert state.static.exposure.since == (None if sleep else 0)
    assert launches == [False, False] and len(urls) == 2

    if cut in ("before_authorization", "contended"):
        assert not seam.sent and seam.frames == ["black", "black"]
    else:
        painted = "pair" if kind == "pair" else "media"
        assert len(seam.sent) == 1 and seam.sent[0][0] == seam.sent[0][1] > 0
        assert seam.frames == (
            [painted] if cut == "uncertain_retirement" else ["black", painted]
        )
    if cut == "uncertain_retirement":
        assert exit_code == 1 and host.status.state == Lifecycle.ERROR
        assert worker.failure == "cleanup_failed"
        assert worker.failure_primary_reason == "cancelled"
        assert surfaces.active == "trusted_image"
        assert (controller._process, controller._control) == seam.prepared
        assert not controller._process.exited()
    else:
        assert exit_code == 0 and host.status.state == Lifecycle.STOPPED
        assert surfaces.active == "none" and controller._process is None
        assert seam.prepared[0].exited()


@pytest.mark.parametrize("retirement_fails", [False, True])
def test_post_ack_read_failure_retires_before_queued_sleep(
    catalog, browser, monkeypatch, retirement_fails
):
    controller, surfaces, urls = browser
    db, policy = repeated_pair(catalog)
    worker = PlaybackWorker.for_surfaces(db, policy, surfaces, Event())
    state = worker._machine
    now = [0.0]
    state.clock = state.static.exposure.clock = lambda: now[0]
    state.updated = now[0]
    state.paused = True
    read_started, fail_read = Event(), Event()
    configuration, publish = state.configuration, controller.publish_frame
    settled = []

    def fail_settlement_read():
        state.configuration = configuration
        read_started.set()
        assert fail_read.wait(JOIN_SECONDS)
        raise DatabaseError()

    def acknowledge(*args, **kwargs):
        result = publish(*args, **kwargs)
        state.configuration = fail_settlement_read
        return result

    def fail_stop():
        assert (controller._process, controller._control) == exact
        raise ChromiumError(Failure.CLEANUP_FAILED)

    worker.start()
    with monkeypatch.context() as patch:
        try:
            assert worker.submit("next").result(timeout=10) == Outcome.OK
            first = state.current
            state.failures = FAILURE_LIMIT - 1
            now[0] = 60
            patch.setattr(controller, "publish_frame", acknowledge)
            repeat = worker.submit("next")
            assert read_started.wait(10)
            exact = controller._process, controller._control
            assert screenshot(controller).getbbox() is not None
            if retirement_fails:
                patch.setattr(controller, "stop", fail_stop)

            def observe_settlement(_):
                # The worker resolves Next before it claims the queued Sleep.
                owner = exact[0].exited(), surfaces.active, state.suppressed
                ledger = state.attempts_left, state.retry_at
                held = state.current, state.planner.history, state.planner._cursor
                exposure = state.paused, state.static.exposure.since
                settled.append((owner, ledger, held, exposure))

            repeat.add_done_callback(observe_settlement)
            sleep = worker.set_output_suppressed(True)
            assert not sleep.done() and worker.local_snapshot()[2] is None
            fail_read.set()
            assert repeat.result(timeout=JOIN_SECONDS) == (
                Outcome.CLEANUP_FAILED if retirement_fails else Outcome.CANCELLED
            )
            assert sleep.result(timeout=JOIN_SECONDS) == (
                Outcome.REJECTED if retirement_fails else Outcome.OK
            )
            [(owner, ledger, held, exposure)] = settled
            assert owner == (
                (False, "trusted_image", False)
                if retirement_fails
                else (True, "none", False)
            )
            assert ledger == (1, 0) and held == (first, (first,), 0)
            assert exposure == (True, 0)
        finally:
            fail_read.set()
            worker.request_shutdown()
            worker.thread.join(JOIN_SECONDS)
    assert not worker.thread.is_alive() and len(urls) == 2
    assert worker.failure == ("cleanup_failed" if retirement_fails else None)
    assert worker.failure_primary_reason == (
        Outcome.CANCELLED if retirement_fails else None
    )


@pytest.mark.parametrize("primary", [None, Outcome.UNAVAILABLE, Outcome.CANCELLED])
def test_post_ack_idle_retires_exact_owner_before_next_completes(
    catalog, browser, monkeypatch, primary
):
    controller, surfaces, urls = browser
    db, policy = repeated_pair(catalog)
    worker = PlaybackWorker.for_surfaces(db, policy, surfaces, Event())
    state = worker._machine
    now = [0.0]
    state.clock = state.static.exposure.clock = lambda: now[0]
    show = state.presenter.show
    exact = sleep = None

    def fail_stop():
        assert (controller._process, controller._control) == exact
        raise ChromiumError(Failure.CLEANUP_FAILED)

    def select_idle_after_ack(*args, **kwargs):
        nonlocal exact, sleep
        shown = show(*args, **kwargs)
        exact = controller._process, controller._control
        assert screenshot(controller).getbbox() is not None
        assert state.planner.history == (first,) and state.current is first
        assert state.paused and state.static.exposure.since == 0
        set_active_sequence(db, None)
        if primary is not None:
            patch.setattr(controller, "stop", fail_stop)
        if primary == Outcome.CANCELLED:
            sleep = worker.set_output_suppressed(True)
            assert not sleep.done()
        return shown

    initial = worker.submit("next")
    worker.start()
    with monkeypatch.context() as patch:
        try:
            assert initial.result(timeout=10) == Outcome.OK
            assert worker.submit("pause").result(timeout=JOIN_SECONDS) == Outcome.OK
            first = state.current
            now[0] = 60
            patch.setattr(state.presenter, "show", select_idle_after_ack)
            outcome = worker.submit("next").result(timeout=10)
            if primary is None:
                assert outcome == Outcome.UNAVAILABLE
                assert exact[0].exited() and surfaces.active == "none"
                assert controller._process is None and not state.presenter._ready
                assert worker.status.state == "idle" and worker.status.paused
                assert state.current is None and state.planner.history == ()
                assert state.planner._cursor == -1
                assert state.static.exposure.key is state.static.exposure.since is None
            else:
                assert outcome == Outcome.CLEANUP_FAILED
                worker.thread.join(JOIN_SECONDS)
                assert not worker.thread.is_alive()
                assert worker.failure == "cleanup_failed"
                assert worker.failure_primary_reason == primary
                assert (controller._process, controller._control) == exact
                assert not exact[0].exited() and surfaces.active == "trusted_image"
                if sleep is not None:
                    assert sleep.result(timeout=JOIN_SECONDS) == Outcome.REJECTED
                assert not state.suppressed
            assert len(urls) == 2
        finally:
            worker.request_shutdown()
            worker.thread.join(JOIN_SECONDS)
    assert not worker.thread.is_alive()


def test_cdp_deadline_alone_bounds_protocol_mutex_wait(browser):
    controller, _, _ = browser
    controller.ensure_started()
    page = controller._control
    # No stop signal to mask a missed deadline. The actual protocol mutex is
    # still held when the production CDP call raises its typed timeout.
    with ThreadPoolExecutor(max_workers=1) as pool, page.connection.protocol_mutex:
        call = pool.submit(lambda: page.check(Deadline(0.1, None)))
        with pytest.raises(ChromiumError, match="cdp_failed"):
            call.result(timeout=1)


@pytest.mark.parametrize("cut", ["deadline", "short_write", "replacement", "unready"])
def test_real_reveal_fails_closed_after_final_transport_check(
    catalog, browser, monkeypatch, cut
):
    controller, surfaces, _ = browser
    db, policy, _ = video_composition(catalog, media="video", repeat=True)
    set_display_power_settings(db, "auto", 5, 300)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    state.paused = True
    assert action(state, "next") == Outcome.OK
    initial = state.current
    now[0] = 60
    candidate = state.planner.inspect(1)
    publish, stop = controller.publish_frame, controller.stop
    prepared = []
    writes = []
    retired = []

    def observe_publish(url, publication, **options):
        owner = controller._process, controller._control
        prepared.append(owner)
        connection = owner[1].connection
        sock = connection.socket
        send_command = connection.send_command

        def intercept(wire, deadline, failure):
            if "postcardPublish?." not in wire:
                return send_command(wire, deadline, failure)
            with monkeypatch.context() as patch:
                patch.setattr(connection, "socket", SocketProbe(sock, send))
                return send_command(wire, deadline, failure)

        def send(frame, flags):
            with _observe_page(controller, owner) as page:
                _alter_prepared_document(page, cut, url)
            written = sock.send(
                frame[: len(frame) // 2] if cut == "short_write" else frame, flags
            )
            writes.append((written, len(frame)))
            return written

        monkeypatch.setattr(connection, "send_command", intercept)
        return publish(url, publication, **options)

    def observe_stop():
        if prepared and controller._control is not None:
            owner = prepared[0]
            assert (controller._process, controller._control) == owner
            assert not owner[0].exited()  # A disconnected transport is not retirement.
            with _observe_page(controller, owner) as page:
                if cut == "deadline":
                    reply = wait_for(lambda: _eval(page, "window.testReveal"))
                    assert reply == [False]
                assert screenshot(SimpleNamespace(_control=page)).getbbox() is None
            retired.append(owner[0])
        stop()

    monkeypatch.setattr(controller, "publish_frame", observe_publish)
    monkeypatch.setattr(controller, "stop", observe_stop)
    assert (
        state.static.present(state, candidate.step, lambda: False, result=candidate)
        == Outcome.UNAVAILABLE
    )
    assert len(writes) == 1
    written, length = writes[0]
    assert written == (length // 2 if cut == "short_write" else length)
    assert len(retired) == 1 and retired[0].exited() and surfaces.active == "none"
    assert state.current is initial and state.planner.history == (initial,)
    assert state.paused and state.static.exposure.since == 0


def _eval(page, expr):
    return page.evaluate(expr, Deadline(1, None), Failure.CDP_FAILED)


def _alter_prepared_document(page, cut, url):
    if cut == "deadline":
        _eval(
            page,
            """(() => {
            const publish = window.postcardPublish;
            window.postcardPublish = (...args) => {
                window.testReveal = [publish(...args)];
                return window.testReveal[0];
            };
        })()""",
        )
        # Entered socket.send after the last Python check. Only Chromium can
        # decline the delayed decision against the original one-second budget.
        Event().wait(1.05)
    elif cut == "replacement":
        deadline = Deadline(1, None)
        page._call("Page.enable", {}, deadline, Failure.CDP_FAILED)
        page._call(
            "Page.setLifecycleEventsEnabled",
            {"enabled": True},
            deadline,
            Failure.CDP_FAILED,
        )
        page.navigate(url, Deadline(1, None), milestone="DOMContentLoaded")
        wait_for(lambda: _eval(page, "window.postcardVideo?.('status').frames > 0"))
    elif cut == "unready":
        # Invalidate the previously confirmed silence without a document change.
        _eval(page, "document.querySelector('video').muted = false")
