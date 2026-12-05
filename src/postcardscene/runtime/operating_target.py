"""Join the one playback and panel owner without taking over their policies."""

from functools import partial
from threading import Lock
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


class PlaybackSuppression:
    """Two committed reasons over #89's boolean command, serialized through ACK."""

    def __init__(self, playback, stop_event, *, schedule=False):
        self._playback = playback
        self._stop = stop_event
        self._lock = Lock()
        self._schedule = schedule
        self._protection = False
        self._failed = False

    def set_schedule(
        self,
        suppressed: bool,
        remaining,
        *,
        require_protection=False,
        release_if_ready=None,
    ):
        return self._set(
            remaining,
            schedule=suppressed,
            require_protection=require_protection,
            release_if_ready=release_if_ready,
        )

    def set_protection(self, suppressed: bool):
        return self._set(lambda: float("inf"), protection=suppressed)

    def _set(
        self,
        remaining,
        *,
        schedule=None,
        protection=None,
        require_protection=False,
        release_if_ready=None,
    ):
        # A competing owner can retry; waiting for its lock must not consume
        # this schedule pass's deadline or admit an obsolete command later.
        if not self._lock.acquire(blocking=False):
            return OperatingResult.UNAVAILABLE
        try:
            if self._failed or self._playback.failure is not None:
                return self._fatal()
            if (
                self._stop.is_set()
                or remaining() <= 0
                or (require_protection and not self._protection)
            ):
                return OperatingResult.UNAVAILABLE
            schedule = self._schedule if schedule is None else schedule
            protection = self._protection if protection is None else protection
            effective = schedule or protection
            if effective != (self._schedule or self._protection):
                outcome = self._apply(effective, remaining, release_if_ready)
                if outcome != OperatingResult.APPLIED:
                    return outcome
            self._schedule, self._protection = schedule, protection
            return OperatingResult.APPLIED
        finally:
            self._lock.release()

    def _apply(self, suppressed, remaining, release_if_ready):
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

    def __call__(self, active, cancelled, remaining):
        if cancelled() or remaining() <= 0:
            return OperatingResult.UNAVAILABLE
        if not active:
            result = self._suppression.set_schedule(True, remaining)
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
        if cancelled() or outcome not in {PanelOutcome.READY, PanelOutcome.DEGRADED}:
            return OperatingResult.UNAVAILABLE

        status = self._panel.status_for_intent(future)
        if status is None or status.operating_active != active:
            return OperatingResult.UNAVAILABLE
        if active and status.protection_sleep:
            # The protection owner must establish its own reason before panel sleep.
            # Check it under the same lock as the schedule release.
            return self._suppression.set_schedule(
                False, remaining, require_protection=True
            )
        if (
            outcome != PanelOutcome.READY
            or status.state != "ready"
            or status.desired_active != active
        ):
            return OperatingResult.UNAVAILABLE
        if active:
            return self._suppression.set_schedule(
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
