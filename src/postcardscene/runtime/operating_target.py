"""Join the one playback and panel owner without taking over their policies."""

from threading import Lock
from time import monotonic

from postcardscene.runtime.panel import Outcome as PanelOutcome
from postcardscene.runtime.presentation import Outcome as PlaybackOutcome
from postcardscene.runtime.schedule import OperatingResult

# A schedule pass can wait for both owners. Leave room in #102's polling
# budget and let longer #112 handshakes continue in their owner thread.
PLAYBACK_WAIT_SECONDS = 4.0
PANEL_WAIT_SECONDS = 8.0


def _wait_for(future, cancelled, seconds):
    deadline = monotonic() + seconds
    while not future.done() and not cancelled():
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        try:
            return future.result(timeout=min(remaining, 0.05))
        except TimeoutError:
            pass
    return future.result() if future.done() else None


class PlaybackSuppression:
    """Two committed reasons over #89's boolean command, serialized through ACK."""

    def __init__(self, playback, stop_event, *, schedule=False):
        self._playback = playback
        self._stop = stop_event
        self._lock = Lock()
        self._schedule = schedule
        self._protection = False
        self._failed = False

    def set_schedule(self, suppressed: bool, *, require_protection=False):
        return self._set(schedule=suppressed, require_protection=require_protection)

    def set_protection(self, suppressed: bool):
        return self._set(protection=suppressed)

    def _set(self, *, schedule=None, protection=None, require_protection=False):
        with self._lock:
            if self._failed or self._playback.failure is not None:
                return self._fatal()
            if self._stop.is_set() or (require_protection and not self._protection):
                return OperatingResult.UNAVAILABLE
            schedule = self._schedule if schedule is None else schedule
            protection = self._protection if protection is None else protection
            effective = schedule or protection
            if effective != (self._schedule or self._protection):
                outcome = self._apply(effective)
                if outcome != OperatingResult.APPLIED:
                    return outcome
            self._schedule, self._protection = schedule, protection
            return OperatingResult.APPLIED

    def _apply(self, suppressed):
        try:
            future = self._playback.set_output_suppressed(suppressed)
            outcome = _wait_for(future, self._stop.is_set, PLAYBACK_WAIT_SECONDS)
            if outcome is None:
                if future.cancel():
                    # A queued command must not take effect after we report failure.
                    return OperatingResult.UNAVAILABLE
                if future.done():
                    outcome = future.result()
                elif self._stop.is_set():
                    # Playback's bounded join owns completion/retirement on stop.
                    return OperatingResult.UNAVAILABLE
                else:
                    return self._fatal()
        except Exception:
            return self._fatal()
        if outcome == PlaybackOutcome.CLEANUP_FAILED:
            return self._fatal()
        return (
            OperatingResult.APPLIED
            if outcome == PlaybackOutcome.OK
            else OperatingResult.UNAVAILABLE
        )

    def _fatal(self):
        self._failed = True
        self._stop.set()
        return OperatingResult.CLEANUP_FAILED


class ScheduleOperatingTarget:
    """One #102 target. Keep the pending #112 generation across polling passes."""

    def __init__(self, suppression: PlaybackSuppression, panel):
        self._suppression = suppression
        self._panel = panel
        self._pending = None

    def __call__(self, active, cancelled):
        if cancelled():
            return OperatingResult.UNAVAILABLE
        if not active:
            result = self._suppression.set_schedule(True)
            if result != OperatingResult.APPLIED:
                return result
        if cancelled():
            return OperatingResult.UNAVAILABLE

        try:
            outcome = self._panel_outcome(active, cancelled)
        except Exception:
            return OperatingResult.CLEANUP_FAILED
        if outcome == PanelOutcome.CLEANUP_FAILED or self._panel.failure is not None:
            return OperatingResult.CLEANUP_FAILED
        if cancelled() or outcome not in {PanelOutcome.READY, PanelOutcome.DEGRADED}:
            return OperatingResult.UNAVAILABLE

        status = self._panel.status
        if status.operating_active != active:
            return OperatingResult.UNAVAILABLE
        if active and status.protection_sleep:
            # The protection owner must establish its own reason before panel sleep.
            # Check it under the same lock as the schedule release.
            return self._suppression.set_schedule(False, require_protection=True)
        if (
            outcome != PanelOutcome.READY
            or status.state != "ready"
            or status.desired_active != active
        ):
            return OperatingResult.UNAVAILABLE
        if active:
            return self._suppression.set_schedule(False)
        return OperatingResult.APPLIED

    def _panel_outcome(self, active, cancelled):
        if self._pending is None or self._pending[0] != active:
            self._pending = active, self._panel.apply_operating(active)
        outcome = _wait_for(self._pending[1], cancelled, PANEL_WAIT_SECONDS)
        if outcome is not None:
            self._pending = None
        # A wait can expire before a valid long wake handshake. Do not
        # supersede that generation on an unchanged decision.
        return outcome
