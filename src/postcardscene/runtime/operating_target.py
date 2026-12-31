"""Join the one playback and panel owner without taking over their policies."""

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
        self._generation = 0
        self._admission = None
        self._grant = None

    def _set_suppressed(self, suppressed, remaining, *, release_if_ready=None):
        self.reason = (
            "retirement"
            if suppressed is True or suppressed == "hold"
            else "configuration"
        )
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

    def admitted(self, generation, admission):
        """Check the same paired admission, including subsequent panel withdrawal."""
        intent = self._settled
        if (
            intent is None
            or generation != self._generation
            or admission is not self._admission
        ):
            return False
        panel = self._panel.status_for_intent(intent)
        return bool(panel and panel.state == "ready" and intent is self._settled)

    def converge(self, worker, snapshot, mode, remaining):
        self.reason = "panel"
        result = self._apply(worker, snapshot, mode, remaining)
        if result == OperatingResult.APPLIED:
            self._generation = worker.status.generation
            self._admission = self._playback.status.admission
        return result

    def _apply(self, worker, snapshot, mode, remaining):
        if self._stop.is_set() or remaining() <= 0:
            return OperatingResult.UNAVAILABLE
        m = worker.maintenance
        waking = bool(m and m.until)
        active = mode != "sleep" or waking
        if self._grant is not None and (not waking or self._grant is not m.token):
            if active and not waking and self._settled:
                self._panel.transfer_active(self._settled)
            else:
                self._settled = self._pending = None
            self._grant = None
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
        if waking and m.started and not ready:
            m.cancel("readiness")
            return OperatingResult.UNAVAILABLE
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
            self.reason = "panel"
            result = self._await_panel(worker, snapshot, mode, active, remaining)
            if result != OperatingResult.APPLIED:
                return result
        if waking:
            m.ready()
            return OperatingResult.APPLIED
        if not active:
            if m:
                m.arm(snapshot)
            return OperatingResult.APPLIED

        def authorize(release):
            def handover():
                release()
                if setup:
                    setup.held = True

            def ready():
                with self._playback._condition:
                    return self._panel.release_if_ready(self._settled, handover)

            try:
                return worker.fence(
                    snapshot,
                    mode,
                    ready,
                )
            except Exception:
                return False

        return self._set_suppressed(requested, remaining, release_if_ready=authorize)

    def _await_panel(self, worker, snapshot, mode, active, remaining):
        m = worker.maintenance
        waking = bool(m and m.until)
        if self._pending is None or self._pending[0] != active:

            def submit():
                if waking and (not m.token or not m.valid()):
                    return False
                if waking:
                    token = self._grant = m.token
                    future, notify = self._panel.reserve_operating(
                        active,
                        authorized=lambda: m.token is token and m.valid(),
                        ready_lost=m.ready_lost,
                    )
                else:
                    future, notify = self._panel.reserve_operating(active)
                self._pending = active, future
                self._settled = None
                return notify

            self.reason = "configuration"
            notify = worker.fence(snapshot, mode, submit)
            if not notify:
                return OperatingResult.UNAVAILABLE
            self.reason = "panel"
            notify()
        future, outcome = self._panel_outcome(active, self._stop.is_set, remaining)
        if waking and not m.valid():
            m.cancel("readiness" if m.ready_lost.is_set() else "timeout")
            return OperatingResult.UNAVAILABLE
        if waking and outcome is None:
            m.pending_wake = future
        if outcome == PanelOutcome.CLEANUP_FAILED or self._panel.failure is not None:
            return self._fatal()
        if outcome != PanelOutcome.READY:
            if waking and outcome is not None:
                m.cancel("failed")
            return OperatingResult.UNAVAILABLE
        self._settled = future
        status = self._panel.status_for_intent(future)
        if not status or status.state != "ready" or status.operating_active != active:
            return OperatingResult.UNAVAILABLE
        return OperatingResult.APPLIED

    def _panel_outcome(self, active, cancelled, remaining):
        future = self._pending[1]
        outcome = _wait_for(future, cancelled, min(PANEL_WAIT_SECONDS, remaining()))
        if outcome is not None:
            self._pending = None
        # A wait can expire before a valid long wake handshake. Do not
        # supersede that generation on an unchanged decision.
        return future, outcome
