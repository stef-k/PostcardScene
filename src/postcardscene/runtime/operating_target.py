"""Join the one playback and panel owner without taking over their policies."""

from functools import partial
from time import monotonic

from postcardscene.runtime.panel import Outcome as PanelOutcome
from postcardscene.runtime.presentation import Outcome as PlaybackOutcome
from postcardscene.runtime.schedule import OperatingResult

PLAYBACK_QUEUE_SECONDS = 4.0
PLAYBACK_RETIRE_SECONDS = 4.0
PANEL_WAIT_SECONDS = 8.0
WAIT_SLICE = 0.05


def _wait_for(future, cancelled, seconds):
    deadline = monotonic() + seconds
    while not future.done() and not cancelled():
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        try:
            return future.result(timeout=min(remaining, WAIT_SLICE))
        except TimeoutError:
            pass
    return future.result() if future.done() else None


class ScheduleOperatingTarget:
    """ScheduleWorker's sole target for the playback and panel owners."""

    def __init__(self, playback, panel, stop_event, *, initially_suppressed):
        self._playback = playback
        self._panel = panel
        self._stop = stop_event
        self._suppressed = initially_suppressed
        self._pending = None
        self._settled = None

    def _set_suppressed(self, suppressed, remaining, *, release_if_ready=None):
        if self._playback.failure is not None:
            return self._fatal()
        if self._stop.is_set() or remaining() <= 0:
            return OperatingResult.UNAVAILABLE
        # Only the schedule thread submits suppression changes. Do not disturb
        # playback by resubmitting an already acknowledged state.
        if suppressed == self._suppressed:
            return OperatingResult.APPLIED

        # Admit a command only if the pass can let an executing retirement
        # finish. Queued work has not acquired renderer authority and can be
        # cancelled. A Future already running must be settled by its owner.
        reserve = PLAYBACK_RETIRE_SECONDS + WAIT_SLICE
        if remaining() <= reserve:
            return OperatingResult.UNAVAILABLE
        try:
            future = self._playback.set_output_suppressed(
                suppressed, release_if_ready=release_if_ready
            )
            outcome = _wait_for(
                future,
                lambda: self._stop.is_set() or future.running(),
                min(PLAYBACK_QUEUE_SECONDS, remaining() - reserve),
            )
            if outcome is None:
                if future.cancel():
                    return OperatingResult.UNAVAILABLE
                outcome = _wait_for(future, self._stop.is_set, PLAYBACK_RETIRE_SECONDS)
                if outcome is None:
                    # Playback's bounded join owns cleanup on shared shutdown.
                    return (
                        OperatingResult.UNAVAILABLE
                        if self._stop.is_set()
                        else self._fatal()
                    )
        except Exception:
            return self._fatal()
        if (
            outcome == PlaybackOutcome.CLEANUP_FAILED
            or self._playback.failure is not None
        ):
            return self._fatal()
        if outcome != PlaybackOutcome.OK:
            return OperatingResult.UNAVAILABLE
        self._suppressed = suppressed
        return OperatingResult.APPLIED

    def _fatal(self):
        self._stop.set()
        return OperatingResult.CLEANUP_FAILED

    def converge(self, worker, snapshot, mode, remaining):
        m = worker.maintenance
        waking = bool(m and m.until)
        active = mode != "sleep" or waking
        requested = {
            "presentation": False,
            "screensaver": "screensaver",
            "sleep": True,
        }[mode]
        status = (
            self._panel.status_for_intent(self._settled)
            if self._settled is not None
            else None
        )
        ready = status and status.state == "ready" and status.operating_active == active
        if not active and m and m.setup.held and self._suppressed is True:
            with m.setup.mailbox:
                if not m.setup.mailbox.wait_for(
                    lambda: not m.setup.held, timeout=min(4, remaining())
                ):
                    return self._fatal()
        if (
            not active
            and m
            and self._suppressed is True
            and self._panel.status.operating_active is False
        ):
            m.arm(snapshot)
        if ready and waking:
            m.ready()
            return OperatingResult.APPLIED
        if ready and self._suppressed == requested and not self._pending:
            return OperatingResult.APPLIED
        setup = self._playback.setup
        if ready and active and setup and setup.live:
            if setup.rebind(mode, remaining):
                self._suppressed = requested
                return OperatingResult.APPLIED
            return OperatingResult.UNAVAILABLE
        if self._suppressed is not True:
            result = self._set_suppressed("hold" if active else True, remaining)
            if result != OperatingResult.APPLIED:
                return result
        if not ready or self._pending:
            if self._pending is None or self._pending[0] != active:

                def submit():
                    if waking and not m.valid():
                        return False
                    future, notify = self._panel.reserve_operating(active)
                    self._pending = active, future
                    self._settled = None
                    return notify

                notify = worker.fence(snapshot, mode, submit)
                if not notify:
                    return OperatingResult.UNAVAILABLE
                notify()
            future, outcome = self._panel_outcome(active, self._stop.is_set, remaining)
            if (
                outcome == PanelOutcome.CLEANUP_FAILED
                or self._panel.failure is not None
            ):
                return self._fatal()
            if outcome != PanelOutcome.READY:
                if waking and outcome is not None:
                    m.cancel("failed")
                return OperatingResult.UNAVAILABLE
            self._settled = future
            status = self._panel.status_for_intent(future)
            if (
                not status
                or status.state != "ready"
                or status.operating_active != active
            ):
                return OperatingResult.UNAVAILABLE
        if waking:
            m.ready()
            return OperatingResult.APPLIED
        if not active:
            if m:
                m.arm(snapshot)
            return OperatingResult.APPLIED

        def authorize(release):
            try:
                return worker.fence(
                    snapshot,
                    mode,
                    lambda: self._panel.release_if_ready(self._settled, release),
                )
            except Exception:
                return False

        return self._set_suppressed(requested, remaining, release_if_ready=authorize)

    def __call__(self, active, cancelled, remaining):
        if cancelled() or remaining() <= 0:
            return OperatingResult.UNAVAILABLE
        if not active:
            result = self._set_suppressed(True, remaining)
            if result != OperatingResult.APPLIED:
                return result
        if cancelled() or remaining() <= 0:
            return OperatingResult.UNAVAILABLE

        try:
            future, outcome = self._panel_outcome(active, cancelled, remaining)
        except Exception:
            return OperatingResult.CLEANUP_FAILED
        if outcome == PanelOutcome.CLEANUP_FAILED or self._panel.failure is not None:
            return OperatingResult.CLEANUP_FAILED
        if cancelled() or outcome != PanelOutcome.READY:
            return OperatingResult.UNAVAILABLE

        status = self._panel.status_for_intent(future)
        if (
            status is None
            or status.state != "ready"
            or status.operating_active != active
        ):
            return OperatingResult.UNAVAILABLE
        if active:
            return self._set_suppressed(
                False,
                remaining,
                release_if_ready=partial(self._panel.release_if_ready, future),
            )
        return OperatingResult.APPLIED

    def _panel_outcome(self, active, cancelled, remaining):
        if self._pending is None or self._pending[0] != active:
            self._pending = active, self._panel.apply_operating(active)
        future = self._pending[1]
        outcome = _wait_for(future, cancelled, min(PANEL_WAIT_SECONDS, remaining()))
        if outcome is not None:
            self._pending = None
        # A wait can expire before a valid long wake handshake. Do not
        # supersede that generation on an unchanged decision.
        return future, outcome
