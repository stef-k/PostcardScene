"""Real SIGTERM ordering at the trusted Canvas reveal transport boundary."""

import signal
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event, get_ident, main_thread
from time import monotonic
from types import SimpleNamespace

import pytest
from test_canvas_video_browser import browser as browser
from test_canvas_video_browser import composition as video_composition
from test_static_canvas import repeated_pair, screenshot, single_image

from postcardscene.graphics.chromium import ChromiumError, Failure, _cdp
from postcardscene.graphics.chromium._errors import Deadline
from postcardscene.runtime import Lifecycle, RuntimeHost, cli
from postcardscene.runtime.playback import JOIN_SECONDS, PlaybackWorker
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import set_display_power_settings

CONTENDED = ("short_mutex", "long_mutex")
UNSENT = ("before_fence", "before_send", *CONTENDED)


class ProtocolContention:
    """Observe the worker queuing on the very lock held by the signal driver."""

    def __init__(self, mutex):
        self.mutex = mutex
        self.owner = get_ident()
        self.attempted = Event()

    def acquire(self, *args, **kwargs):
        if get_ident() == self.owner and self.mutex.locked():
            self.attempted.set()
        return self.mutex.acquire(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self.mutex, name)

    def __enter__(self):
        self.acquire()

    def __exit__(self, *exc):
        self.mutex.release()


class RevealWire:
    """Record the real socket write of the framed reveal, not mere queuing."""

    def __init__(self, socket):
        self.socket = socket
        self.frame = None
        self.sent = []

    def __getattr__(self, name):
        return getattr(self.socket, name)

    def send(self, data, *args):
        count = self.socket.send(data, *args)
        if count and data == self.frame:
            self.sent.append(count)
        return count

    def sendall(self, data, *args):
        self.socket.sendall(data, *args)
        if data == self.frame:
            self.sent.append(len(data))


def _snapshot(controller, owner):
    # The production CDP socket may be blocked or have a reply pending. Inspect
    # the same target and loader from a separate connection, with no navigation.
    deadline = Deadline(1, None)
    process, page = owner
    with _cdp.connect_browser(controller._profile, process, deadline) as connection:
        observer = _cdp.PageControl(connection, process)
        result, _ = observer._call(
            "Target.attachToTarget",
            {"targetId": page._target, "flatten": True},
            deadline,
            Failure.CDP_FAILED,
        )
        observer._session = result["sessionId"]
        frame = observer._main_frame(deadline, Failure.CDP_FAILED)
        assert (frame["id"], frame["loaderId"]) == page._frame_document
        return screenshot(SimpleNamespace(_control=observer))


class RevealCut:
    def __init__(self, controller, patch, cut):
        self.controller, self.patch, self.cut = controller, patch, cut
        self.at_cut, self.release = Event(), Event()
        self.prepared = None
        self.contention = None
        self.mutex_held = Event()
        self.wire = None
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
        evaluate, receive = page.evaluate, page._receive
        connection = page.connection
        self.wire = RevealWire(connection.socket)
        self.patch.setattr(connection, "socket", self.wire)

        def evaluate_reveal(expression, *args, **options):
            if "postcardPublish?." not in expression:
                return evaluate(expression, *args, **options)
            if self.cut != "before_fence":
                self.sample()
            self.arm_transport(connection)
            if self.cut in ("delayed_ack", "uncertain_retirement"):
                self.patch.setattr(page, "_receive", before_reply)
            value = evaluate(expression, *args, **options)
            if self.cut == "acknowledged":
                assert value is True
                self.checkpoint()
            return value

        def before_reply(*args):
            assert len(self.wire.sent) == 1
            self.patch.setattr(page, "_receive", receive)
            self.checkpoint()
            return receive(*args)

        def authorize():
            publication.authorize()
            self.sample()
            self.checkpoint()

        self.patch.setattr(page, "evaluate", evaluate_reveal)
        if self.cut == "before_fence":
            return self.publish(
                url, replace(publication, authorize=authorize), **kwargs
            )
        return self.publish(url, publication, **kwargs)

    def arm_transport(self, connection):
        protocol, worker = connection.protocol, get_ident()
        drain = protocol.data_to_send

        def after_framing():
            frames = drain()
            if get_ident() == worker and self.wire.frame is None:
                (self.wire.frame,) = frames
                if self.cut == "before_send":
                    self.checkpoint()
            return frames

        self.patch.setattr(protocol, "data_to_send", after_framing)
        if self.cut in CONTENDED:
            self.contention = ProtocolContention(connection.protocol_mutex)
            self.patch.setattr(connection, "protocol_mutex", self.contention)
            self.at_cut.set()
            assert self.mutex_held.wait(JOIN_SECONDS)

    def signal_driver(self, host, finished):
        try:
            assert self.at_cut.wait(JOIN_SECONDS)
            if self.cut not in CONTENDED:
                if self.cut not in UNSENT:
                    self.sample()
                return self.request_stop(host)
            with self.contention.mutex:
                self.mutex_held.set()
                assert self.contention.attempted.wait(JOIN_SECONDS)
                assert not self.wire.sent
                requested_at = self.request_stop(host)
                if self.cut == "long_mutex":
                    assert finished.wait(JOIN_SECONDS), (
                        "Host teardown waited on protocol mutex"
                    )
                    # Keep the actual lock contended beyond the one-second CDP budget.
                    Event().wait(1.05)
                return requested_at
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
        return requested_at


def _restore_held(state, controller, surfaces, first, now):
    tick = state.tick
    held = []

    def restore(cancelled):
        if not held:
            assert first.result(timeout=0) == Outcome.OK
            held.append((state.planner.history, state.planner._cursor, state.current))
            assert screenshot(controller).getbbox() is not None
            initial_process = controller._process
            state.clear(retire_owner=True)
            assert initial_process.exited() and surfaces.active == "none"
            now[0] = 60
        return tick(cancelled)

    return restore, held


@pytest.mark.parametrize("kind", ["single", "pair", "paused_video"])
@pytest.mark.parametrize(
    "cut", [*UNSENT, "acknowledged", "delayed_ack", "uncertain_retirement"]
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
        request = pool.submit(seam.signal_driver, host, finished)
        exit_code = cli.main()
        finished_at = monotonic()
        finished.set()
        assert finished_at - request.result() < JOIN_SECONDS

    assert not worker.thread.is_alive()
    assert (state.planner.history, state.planner._cursor) == held[0][:2]
    assert len(held[0][0]) == 1 and held[0][0][0] == held[0][2]
    assert state.paused and state.static.exposure.since == 0
    assert launches == [False, False] and len(urls) == 2

    if cut in UNSENT:
        assert not seam.wire.sent and seam.frames == ["black", "black"]
    else:
        painted = "pair" if kind == "pair" else "media"
        assert seam.wire.sent == [len(seam.wire.frame)]
        assert seam.frames[:2] == ["black", painted]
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
