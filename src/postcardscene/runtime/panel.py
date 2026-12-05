"""Single panel owner; no playback or scheduling policy."""

from concurrent.futures import Future
from dataclasses import dataclass, replace
from enum import StrEnum
from threading import Event, Lock, Thread
from time import monotonic
from typing import Literal

from postcardscene.power import Kind, PowerResult, Reason, State, Status
from postcardscene.settings import get_display_power_settings

POLL_SECONDS = 15.0
TEST_SECONDS = 5.0
JOIN_SECONDS = 5.0


class Outcome(StrEnum):
    READY = "ready"
    DEGRADED = "degraded"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"
    STOPPED = "stopped"
    CLEANUP_FAILED = "cleanup_failed"


@dataclass(frozen=True)
class PanelStatus:
    state: Literal["starting", "ready", "degraded", "stopping", "stopped", "error"] = (
        "starting"
    )
    configured_backend: Literal["auto", "cec", "ddc", "signal"] = "auto"
    active_backend: Kind | None = None
    operating_active: bool | None = True
    protection_sleep: bool = False
    diagnostic_active: bool | None = None
    signal_sleep_owned: bool = False
    physical: State = State.UNKNOWN
    signal: State = State.UNKNOWN
    evidence: Literal["physical", "signal_only", "none"] = "none"
    reason: Reason | Literal["settings_unavailable", "wake_delay"] = Reason.UNAVAILABLE

    @property
    def desired_active(self) -> bool | None:
        if self.protection_sleep:
            return False
        if self.diagnostic_active is not None:
            return self.diagnostic_active
        return self.operating_active


class PanelCoordinator:
    """Own injected #111 capabilities exclusively. Settings reads must be bounded.

    Intent methods return one generation's Future. Callers use result(timeout=...)
    to wait boundedly; timeout does not retract policy. A newer intent supersedes
    the prior pending generation, without a replay queue. Only READY establishes
    effective target convergence for that generation. Use status_for_intent
    before acting on a settled result.
    """

    def __init__(
        self,
        database,
        stop_event,
        *,
        cec,
        ddc,
        signal,
        wait_for_operating=False,
        clock=monotonic,
    ):
        self.database = database
        self.stop_event = stop_event
        self._backends = (cec, ddc, signal)
        self._clock = clock
        self._lock = Lock()
        self._changed = Event()
        self._status = PanelStatus(
            operating_active=None if wait_for_operating else True
        )
        self._signal_handoff: Literal["startup", "wake"] | None = (
            "startup" if wait_for_operating else None
        )
        self._failure = None
        self._generation = 0
        self._pending = None
        self._settled = None
        self._expires = None
        self._selected = None
        self._usable = False
        self._command_issued = False
        self._selection_choice = None
        self._wake_verified_at = None
        self._wake_pending = False
        self._pass_generation = 0
        self._deadline = float("inf")
        self.thread = Thread(target=self._run, name="panel-power", daemon=True)

    @property
    def status(self):
        with self._lock:
            return self._status

    def status_for_intent(self, result: Future[Outcome]) -> PanelStatus | None:
        """Read current status only for the generation that settled this Future."""
        with self._lock:
            if self._settled is result and not self.stop_event.is_set():
                return self._status
            return None

    @property
    def intentional_signal_sleep(self) -> bool:
        """Yield #63 output mutation to the panel through a signal sleep/wake."""
        with self._lock:
            s = self._status
            return s.signal_sleep_owned or self._signal_handoff is not None

    def _hold_signal_for_sleep(self):
        # Called under the intent lock, including diagnostic expiry. A reversal
        # cannot open a gap between a sleep intent and the panel's next readback.
        s = self._status
        if s.desired_active is False:
            self._wake_verified_at = None
            if s.active_backend in {None, Kind.SIGNAL}:
                self._signal_handoff = "wake"

    @property
    def failure(self):
        with self._lock:
            return self._failure

    def _publish(self, *, generation=None, **changes):
        with self._lock:
            if self._failure is None and (
                generation is None or generation == self._generation
            ):
                self._status = replace(self._status, **changes)

    def _transition_intent(self, *, pending=None, **changes):
        # Under the intent lock: publish the new target and withdraw readiness
        # together. The last observation still describes the selected backend,
        # not convergence for a different target.
        status = replace(self._status, **changes)
        if status.desired_active != self._status.desired_active:
            status = replace(status, state="starting", reason=Reason.UNAVAILABLE)
        elif pending is not None:
            status = replace(status, state="starting")
        self._status = status
        self._hold_signal_for_sleep()
        self._generation += 1
        self._settled = None
        previous, self._pending = self._pending, pending
        return previous

    def _intent(self, field, value):
        if type(value) is not bool:
            raise ValueError("Panel intent must be boolean")
        result = Future()
        result.set_running_or_notify_cancel()
        with self._lock:
            if self.stop_event.is_set():
                outcome = Outcome.STOPPED
            elif field == "diagnostic_active" and (
                self._status.operating_active is None
                or (value and self._status.protection_sleep)
            ):
                # Until the first operating intent there is no policy to restore.
                outcome = Outcome.REJECTED
            else:
                if field == "diagnostic_active":
                    self._expires = self._clock() + TEST_SECONDS
                previous = self._transition_intent(pending=result, **{field: value})
                outcome = None
        # Future callbacks may reenter the coordinator; never run them under lock.
        if outcome is not None:
            result.set_result(outcome)
        else:
            if previous is not None:
                previous.set_result(Outcome.SUPERSEDED)
            self._changed.set()
        return result

    def apply_operating(self, active: bool) -> Future[Outcome]:
        return self._intent("operating_active", active)

    def set_protection(self, sleep: bool) -> Future[Outcome]:
        return self._intent("protection_sleep", sleep)

    def request_test(self, active: bool) -> Future[Outcome]:
        return self._intent("diagnostic_active", active)

    def start(self):
        self.thread.start()

    def join(self):
        with self._lock:
            if self._status.state not in {"stopped", "error"}:
                self._status = replace(self._status, state="stopping")
            self.stop_event.set()
        self._changed.set()
        self.thread.join(JOIN_SECONDS)
        if self.thread.is_alive():
            self._fatal("shutdown_timeout")
        if self.failure is not None:
            raise RuntimeError("Panel coordinator failed: " + self.failure)

    def _fatal(self, reason):
        with self._lock:
            self._failure = self._failure or reason
            self._status = replace(
                self._status,
                state="error",
                reason=Reason.CLEANUP_FAILED,
                physical=State.UNKNOWN,
                signal=State.UNKNOWN,
                evidence="none",
            )
            self.stop_event.set()
        self._changed.set()

    def _settle(self, generation, outcome):
        with self._lock:
            pending = None
            if generation == self._generation:
                pending, self._pending = self._pending, None
                if pending is not None:
                    self._settled = pending
        if pending is not None:
            pending.set_result(outcome)

    def _expire_test(self):
        expired = None
        with self._lock:
            if (
                not self.stop_event.is_set()
                and self._expires is not None
                and self._clock() >= self._expires
            ):
                self._expires = None
                expired = self._transition_intent(diagnostic_active=None)
        if expired is not None:
            expired.set_result(Outcome.SUPERSEDED)

    def _cancelled(self):
        with self._lock:
            return self._pass_cancelled(self._clock())

    def _pass_cancelled(self, now):
        return (
            self._failure is not None
            or self.stop_event.is_set()
            or self._generation != self._pass_generation
            or now >= self._deadline
            or (self._expires is not None and now >= self._expires)
        )

    def _call(self, backend, method):
        if self._cancelled():
            return PowerResult(backend.kind, Status.CANCELLED, Reason.CANCELLED)
        result = getattr(backend, method)(self._cancelled)
        if result.cleanup_failed or result.status == Status.CLEANUP_FAILED:
            self._fatal("cleanup_failed")
        elif backend is self._selected and method in {"probe", "observe"}:
            self._invalidate_observation(result)
        return result

    def _invalidate_observation(self, result):
        # A current owner's readback can withdraw evidence even if the intent
        # was superseded. Only _readiness can publish fresh evidence for a pass.
        with self._lock:
            s = self._status
            if (
                self._failure is not None
                or self.stop_event.is_set()
                or s.state == "stopping"
                or result.status == Status.CANCELLED
            ):
                return
            if (s.state == "ready" or s.evidence != "none") and (
                not self._matches(result, s.desired_active)
                or (result.physical, result.signal) != (s.physical, s.signal)
            ):
                self._mark_pending(s.active_backend)

    def _mark_pending(self, kind):
        # Called with the status lock before another probe or command can run.
        self._status = replace(
            self._status,
            active_backend=kind,
            state="starting",
            reason=Reason.UNAVAILABLE,
            physical=State.UNKNOWN,
            signal=State.UNKNOWN,
            evidence="none",
        )

    @staticmethod
    def _matches(result, active):
        wanted = State.ON if active else State.OFF
        return (result.status == Status.PHYSICAL and result.physical == wanted) or (
            result.status == Status.SIGNAL_ONLY and result.signal == wanted
        )

    def _select(self, choice):
        candidates = self._backends
        if choice != "auto":
            candidates = (self._backends[("cec", "ddc", "signal").index(choice)],)
        for backend in candidates:
            result = self._call(backend, "probe")
            # Unknown capability is not permission to probe another owner.
            candidate = result.status != Status.UNAVAILABLE or choice != "auto"
            with self._lock:
                cancelled = self._pass_cancelled(self._clock())
                # A cancelled first Signal probe cannot release a held output.
                held_signal = (
                    backend.kind == Kind.SIGNAL and self._signal_handoff is not None
                )
                if candidate and (
                    not cancelled or (held_signal and not self.stop_event.is_set())
                ):
                    self._set_backend(backend, choice, result)
                if cancelled or candidate:
                    return result
        with self._lock:
            if not self._pass_cancelled(self._clock()):
                self._set_backend(None, choice, result)
        return result

    def _set_backend(self, backend, choice, result):
        # Called under the intent lock. Only a provisional hold can reach a
        # physical selection: _can_replace excludes a selected Signal handoff.
        replacing = backend is not self._selected
        self._selected = backend
        self._command_issued = False
        self._usable = result.status in {Status.PHYSICAL, Status.SIGNAL_ONLY}
        self._selection_choice = choice
        kind = backend.kind if backend is not None else None
        if kind in {Kind.CEC, Kind.DDC}:
            self._signal_handoff = None
        if replacing:
            self._mark_pending(kind)
        self._hold_signal_for_sleep()

    def _can_replace(self, choice, result, active):
        with self._lock:
            return (
                not self._pass_cancelled(self._clock())
                and not self._wake_pending
                and not self._status.signal_sleep_owned
                and not (
                    result.backend == Kind.SIGNAL and self._signal_handoff is not None
                )
                and (
                    not self._command_issued or (active and self._matches(result, True))
                )
                and (
                    choice != self._selection_choice
                    or (
                        choice == "auto"
                        and not self._command_issued
                        and result.status == Status.UNAVAILABLE
                    )
                )
            )

    def _observation_cancelled(self, result, active, now):
        # Invalidate timing evidence even when the pass can no longer publish.
        # The handoff itself is not evidence and must survive the cancellation.
        cancelled = self._pass_cancelled(now)
        if not active or cancelled or not self._matches(result, True):
            self._wake_verified_at = None
            if active and result.backend == Kind.SIGNAL:
                if self._signal_handoff == "startup" or self._matches(result, False):
                    self._signal_handoff = "wake"
        return cancelled

    def _reconcile(self, active, settings):
        choice = settings.display_power_backend
        if self._selected is None:
            result = self._select(choice)
        else:
            result = self._call(self._selected, "observe")
            if self._can_replace(choice, result, active):
                result = self._select(choice)
        if (
            not active
            and self._selected is not None
            and self._selected.kind == Kind.SIGNAL
            and self._matches(result, False)
        ):
            # Observing an already-off output establishes sleep ownership too.
            self._publish(signal_sleep_owned=True)
        with self._lock:
            if self._observation_cancelled(result, active, self._clock()):
                return False
        if result.status in {Status.PHYSICAL, Status.SIGNAL_ONLY}:
            self._usable = True
        if self._selected is not None and not self._matches(result, active):
            if self._usable and result.status != Status.CANCELLED:
                if self._selected.kind == Kind.SIGNAL:
                    with self._lock:
                        self._signal_handoff = "wake"
                        if not active:
                            self._status = replace(
                                self._status, signal_sleep_owned=True
                            )
                self._command_issued = True
                self._wake_pending = active
                result = self._call(
                    self._selected, "request_on" if active else "request_off"
                )
        return self._readiness(result, active, settings.display_wake_delay_seconds)

    def _readiness(self, result, active, wake_delay):
        matched = self._matches(result, active)
        signal = result.backend == Kind.SIGNAL
        with self._lock:
            now = self._clock()
            if self._observation_cancelled(result, active, now):
                return False
            self._status = replace(
                self._status,
                physical=result.physical,
                signal=result.signal,
                evidence=result.evidence,
            )
            signal_owned = self._status.signal_sleep_owned
            if not active:
                self._wake_pending = False
            elif matched and (
                self._wake_pending
                or (signal and (signal_owned or self._signal_handoff == "wake"))
            ):
                self._wake_pending = True
                if self._wake_verified_at is None:
                    self._wake_verified_at = now
                if now < self._wake_verified_at + wake_delay:
                    self._status = replace(
                        self._status, state="starting", reason="wake_delay"
                    )
                    return None
                self._wake_verified_at = None
                self._wake_pending = False
            if signal and active and matched:
                self._signal_handoff = None
                signal_owned = False
            self._status = replace(
                self._status,
                state="ready" if matched else "degraded",
                reason=result.reason,
                signal_sleep_owned=signal_owned,
            )
            return matched

    def _tick(self):
        self._deadline = self._clock() + POLL_SECONDS
        self._expire_test()
        with self._lock:
            generation = self._generation
        try:
            settings = get_display_power_settings(self.database)
        except Exception:
            with self._lock:
                self._wake_verified_at = None
            self._publish(
                generation=generation, state="degraded", reason="settings_unavailable"
            )
            self._settle(generation, Outcome.DEGRADED)
            return
        self._publish(configured_backend=settings.display_power_backend)
        with self._lock:
            generation, active = self._generation, self._status.desired_active
        if active is None:
            return
        self._pass_generation = generation
        ready = self._reconcile(active, settings)
        if self._cancelled():
            if self._clock() >= self._deadline:
                self._publish(
                    generation=generation,
                    state="degraded",
                    reason=Reason.TIMEOUT,
                    physical=State.UNKNOWN,
                    signal=State.UNKNOWN,
                    evidence="none",
                )
                self._settle(generation, Outcome.DEGRADED)
            return
        if ready is not None:
            self._settle(generation, Outcome.READY if ready else Outcome.DEGRADED)
        else:
            with self._lock:
                if self._wake_verified_at is not None:
                    return self._wake_verified_at + settings.display_wake_delay_seconds

    def _wait(self, deadline):
        # Event.wait supplies immediate intent wakeups; short slices also observe
        # the independently owned shared stop event without a helper thread.
        while not self.stop_event.is_set():
            remaining = deadline - self._clock()
            if remaining <= 0 or self._changed.wait(min(remaining, 0.05)):
                return

    def _run(self):
        try:
            while not self.stop_event.is_set():
                self._changed.clear()
                started = self._clock()
                wake_deadline = self._tick()
                with self._lock:
                    deadlines = [started + POLL_SECONDS]
                    if self._expires is not None:
                        deadlines.append(self._expires)
                    if wake_deadline is not None:
                        deadlines.append(wake_deadline)
                self._wait(min(deadlines))
        except BaseException:
            self._fatal("worker_failed")
        finally:
            self._publish(state="stopped", diagnostic_active=None)
            self._settle(
                self._generation,
                Outcome.CLEANUP_FAILED if self.failure else Outcome.STOPPED,
            )
