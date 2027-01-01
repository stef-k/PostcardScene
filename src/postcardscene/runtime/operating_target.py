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
        self._local_wake = False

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
        if suppressed is True and self._playback.setup:
            # A later timeout increase must not revive pre-Sleep interaction.
            with self._playback.setup.mailbox:
                self._playback.setup.last_input = None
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
        if result == OperatingResult.APPLIED or (
            result == OperatingResult.DEFERRED and not self._playback.setup.in_setup
        ):
            self._generation = worker.status.generation
            self._admission = self._playback.status.admission
        return result

    def _apply(self, worker, snapshot, mode, remaining):
        if self._stop.is_set() or remaining() <= 0:
            return OperatingResult.UNAVAILABLE
        setup = self._playback.setup
        wake = getattr(worker, "wake", None)
        if setup and setup.defers(mode, snapshot.inactivity_minutes):
            return OperatingResult.DEFERRED
        waking = bool(
            wake
            and mode == "sleep"
            and (
                worker.waking or self._pending and self._pending[0] and self._local_wake
            )
        )
        if wake and (mode != "sleep" or waking):
            wake.close()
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
        if ready and self._suppressed == requested and not self._pending and not waking:
            if not active and wake:
                wake.arm()
            return OperatingResult.APPLIED
        if self._suppressed is not True:
            result = self._set_suppressed("hold" if active else True, remaining)
            if result != OperatingResult.APPLIED:
                return result
        if not ready or self._pending:
            self.reason = "panel"
            self._local_wake = waking
            result = self._await_panel(worker, snapshot, mode, active, remaining)
            if result != OperatingResult.APPLIED:
                if waking and not self._pending:
                    wake.state = "failed"
                    worker.changed.set()
                return result
        if waking:
            entry = setup.wake_peer(remaining)
            if entry and worker.fence(
                snapshot, mode, lambda: setup.wake(snapshot, *entry)
            ):
                return OperatingResult.DEFERRED
            wake.state = "failed"
            worker.changed.set()
            return OperatingResult.UNAVAILABLE
        if not active:
            if wake:
                wake.arm()
            return OperatingResult.APPLIED

        return self._release(worker, snapshot, mode, requested, remaining)

    def _release(self, worker, snapshot, mode, requested, remaining):
        setup = self._playback.setup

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
        if self._pending is None or self._pending[0] != active:

            def submit():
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
        if outcome == PanelOutcome.CLEANUP_FAILED or self._panel.failure is not None:
            return self._fatal()
        if outcome != PanelOutcome.READY:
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
