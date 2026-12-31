"""Single panel owner; no playback or scheduling policy."""

import logging
import sqlite3
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import replace
from threading import Event, Lock, Thread
from time import monotonic

from postcardscene.power import (
    CecBackend,
    Kind,
    PowerResult,
    Reason,
    State,
    Status,
    Transmission,
)
from postcardscene.runtime.panel_state import (
    CecWake,
    Outcome,
    PanelStatus,
    WakeState,
    intent_notification,
    matches,
    signal_readiness,
)
from postcardscene.settings import get_display_power_settings, set_compatibility_handoff

POLL_SECONDS = 15.0
JOIN_SECONDS = 5.0


class _HandoffUnavailable(Exception):
    pass


def _storage_reason(stage, error):
    code = getattr(getattr(error, "orig", error), "sqlite_errorcode", 0)
    if code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return stage + "_busy"
    return stage + "_unavailable"


class PanelCoordinator:
    """Own injected #111 capabilities exclusively. Settings reads must be bounded.

    apply_operating returns one generation's Future. Callers use result(timeout=...)
    to wait boundedly; timeout does not retract policy. A newer intent supersedes
    the prior pending generation, without a replay queue. Only READY establishes
    effective target convergence for that generation. A status lookup is only
    a snapshot. Use release_if_ready to change presentation suppression.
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
        controls=None,
        clock=monotonic,
    ):
        self.database = database
        self._policy = None  # Detached snapshot owned by the reconciliation thread.
        self._controls = controls
        self._wake = WakeState(handoff="startup" if wait_for_operating else None)
        self.stop_event = stop_event
        self._backends = (cec, ddc, signal)
        self._provisioning = (
            cec if isinstance(cec, CecBackend) and cec.provisioning_enabled else None
        )
        self._clock = clock
        self._lock = Lock()
        self._changed = Event()
        self._status = PanelStatus(
            operating_active=None if wait_for_operating else True
        )
        self._failure = None
        self._generation = 0
        self._authorized = None
        self._pending = None
        self._settled = None
        self._selected = None
        self._usable = False
        self._command_issued = False
        self._selection_choice = None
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

    def release_if_ready(
        self, result: Future[Outcome], release: Callable[[], None]
    ) -> bool:
        """Order one in-memory suppression change against intent/readiness loss."""
        with self._lock:
            if (
                self._settled is not result
                or self.stop_event.is_set()
                or self._status.state != "ready"
                or self._status.operating_active is not True
            ):
                return False
            release()
            return True

    def transfer_active(self, intent):
        with self._lock:
            if (
                intent is not None
                and self._settled is intent
                and self._status.operating_active
            ):
                self._authorized = None

    def while_active(self, change):
        """A setup hold can change only under the settled Active intent."""
        with self._lock:
            current = self._settled
        return current is not None and self.release_if_ready(current, change)

    @property
    def intentional_signal_sleep(self) -> bool:
        """Yield #63 output mutation to the panel through a signal sleep/wake."""
        with self._lock:
            s = self._status
            return s.signal_sleep_owned or self._wake.handoff is not None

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

    def _transition_intent(self, active, pending):
        # Under the intent lock: publish the new target and withdraw readiness
        # together. The last observation still describes the selected backend,
        # not convergence for a different target.
        if active != self._status.operating_active:
            self._wake.transition(active, self._selected)
        self._status = self._status.transition(active)
        self._wake.hold_signal_for_sleep(self._status)
        self._generation += 1
        self._settled = None
        previous, self._pending = self._pending, pending
        return previous

    def apply_operating(self, active: bool) -> Future[Outcome]:
        result, notify = self.reserve_operating(active)
        notify()
        return result

    def reserve_operating(self, active, *, authorized=None):
        """Order intent now, wake the backend only after releasing the DB writer."""
        if type(active) is not bool:
            raise ValueError("Panel intent must be boolean")
        result = Future()
        result.set_running_or_notify_cancel()
        with self._lock:
            if self.stop_event.is_set():
                outcome = Outcome.STOPPED
            else:
                self._authorized = authorized
                previous = self._transition_intent(active, result)
                outcome = None

        return result, intent_notification(
            result, previous if outcome is None else None, outcome, self._changed
        )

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

    def _cancelled(self):
        with self._lock:
            return self._pass_cancelled(self._clock())

    def _pass_cancelled(self, now):
        return (
            self._failure is not None
            or self.stop_event.is_set()
            or self._generation != self._pass_generation
            or (self._authorized is not None and not self._authorized())
            or now >= self._deadline
        )

    def _call(self, backend, method, *, selecting=None):
        # A probe belongs to the candidate. Later reads use the selected owner.
        combined = (
            backend.kind == Kind.SIGNAL
            and (selecting or self._selection_choice) == "signal_cec"
        )
        if self._cancelled() or (combined and not self._change_handoff(True)):
            return PowerResult(
                backend.kind,
                Status.CANCELLED,
                Reason.CANCELLED,
                transmission=Transmission.NOT_SENT,
            )
        result = getattr(backend, method)(self._cancelled)
        if result.cleanup_failed or result.status == Status.CLEANUP_FAILED:
            self._fatal("cleanup_failed")
        elif method in {"probe", "observe"} and (
            backend is self._selected
            or (
                self._selection_choice == "signal_cec" and backend is self._provisioning
            )
        ):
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
            if s.contradicted_by(result):
                if s.active_backend == "signal_cec" and self._wake.cec:
                    self._wake.cec.completed = False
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

    def _change_handoff(self, pending, wake=None, *, retry=False):
        if self._policy.compatibility_handoff == pending:
            return True

        def authorize():
            # The writer has validated the snapshot. Later Sleep owns a new
            # obligation even if this transaction has yet to commit.
            with self._lock:
                return (
                    not self._pass_cancelled(self._clock())
                    and self._status.operating_active
                    and self._wake.consume_discharge(
                        wake, self._selection_choice, self._command_issued, retry
                    )
                )

        try:
            set_compatibility_handoff(
                self.database, self._policy, pending, authorize_clear=authorize
            )
        except Exception as error:
            if not pending and wake is None:
                with self._lock:
                    self._wake.unused_reservation = self._wake.unused_probe(
                        self._selection_choice, self._command_issued
                    )
            raise _HandoffUnavailable(
                _storage_reason("acquire" if pending else "discharge", error)
            ) from error
        self._policy = replace(self._policy, compatibility_handoff=int(pending))
        return not self._cancelled()

    def _select(self, choice):
        candidates = self._backends
        if choice == "signal_cec":
            candidates = (self._backends[2],)
        elif choice != "auto":
            candidates = (self._backends[("cec", "ddc", "signal").index(choice)],)
        for backend in candidates:
            result = self._call(backend, "probe", selecting=choice)
            # Unknown capability is not permission to probe another owner.
            candidate = result.status != Status.UNAVAILABLE or choice != "auto"
            with self._lock:
                cancelled = self._pass_cancelled(self._clock())
                # A cancelled first Signal probe cannot release a held output.
                held_signal = (
                    backend.kind == Kind.SIGNAL and self._wake.handoff is not None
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
        # Called under the intent lock. A physical selection can clear the
        # provisional startup hold, but cannot take over an owned Signal wake.
        replacing = backend is not self._selected
        self._selected = backend
        self._command_issued = False
        self._usable = result.status in {Status.PHYSICAL, Status.SIGNAL_ONLY}
        self._selection_choice = choice
        kind = backend.kind if backend is not None else None
        if kind in {Kind.CEC, Kind.DDC}:
            self._wake.handoff = None
        if choice == "signal_cec":
            kind = choice
        if replacing or kind != self._status.active_backend:
            self._wake.verified_sleep = False
            self._wake.cec = None
            self._mark_pending(kind)
        self._wake.hold_signal_for_sleep(self._status)

    def _can_replace(self, settings, result, active):
        choice = settings.display_power_backend
        with self._lock:
            if (
                self._pass_cancelled(self._clock())
                or self._wake.pending
                or self._status.signal_sleep_owned
            ):
                return False
            if settings.compatibility_handoff or (
                not active and self._selection_choice == "signal_cec"
            ):
                return False
            if result.backend == Kind.SIGNAL:
                return self._wake.can_replace_signal(
                    self._selection_choice, choice, result, active, self._command_issued
                )
            return (
                not self._command_issued or (active and matches(result, True))
            ) and (
                choice != self._selection_choice
                or (
                    choice == "auto"
                    and not self._command_issued
                    and result.status == Status.UNAVAILABLE
                )
            )

    def _observation_cancelled(self, result, active, now):
        cancelled = self._pass_cancelled(now)
        self._wake.observe(result, active, self._selection_choice, cancelled)
        return cancelled

    def _request_cec_wake(self, wake=None):
        with self._lock:
            if self._pass_cancelled(self._clock()):
                return PowerResult(Kind.CEC, Status.CANCELLED, Reason.CANCELLED)
            scheduled = wake is not None
            if not scheduled:
                wake = self._wake.cec = CecWake()
        result = self._call(self._backends[0], "request_on")
        with self._lock:
            dispatched = result.transmission != Transmission.NOT_SENT
            if dispatched:
                # Even a superseded request can have acquired command authority.
                self._command_issued = True
            if self._wake.cec is wake:
                if dispatched:
                    wake.attempt = result
                elif not scheduled:
                    # Ordinary reconciliation still needs a fresh observation.
                    self._wake.cec = None
        return result

    def _reconcile_cec_wake(self, wake):
        if wake.attempt is None:
            # Revalidate and send before trusting power status on a pending edge.
            result = self._request_cec_wake(wake)
        else:
            result = self._call(self._backends[0], "observe")
        return wake.evidence(result)

    def _reconcile(self, active, settings):
        choice = (
            "signal_cec"
            if settings.compatibility_handoff
            else settings.display_power_backend
        )
        with self._lock:
            wake = self._wake.for_pass(active, self._selection_choice, settings)
            if settings.compatibility_handoff:
                self._wake.handoff = "wake"
        if settings.compatibility_handoff and self._selection_choice != "signal_cec":
            # Also covers a lost commit acknowledgement while changing owners.
            result = self._select("signal_cec")
            wake = None
        elif wake is not None and self._selection_choice != "signal_cec":
            if choice in {"ddc", "signal", "signal_cec"} and not self._command_issued:
                # Explicit replacement is still possible before any power command.
                result = self._select(choice)
                wake = None
            else:
                result = self._reconcile_cec_wake(wake)
                return self._readiness(
                    result, active, settings.display_wake_delay_seconds
                )
        elif self._selected is None:
            result = self._select(choice)
        else:
            result = self._call(self._selected, "observe")
            if self._can_replace(settings, result, active):
                if not self._change_handoff(False, wake):
                    return False
                result = self._select(choice)
        if (
            not active
            and self._selected is not None
            and self._selected.kind == Kind.SIGNAL
            and matches(result, False)
        ):
            # Observing an already-off output establishes sleep ownership too.
            self._publish(signal_sleep_owned=True)
        with self._lock:
            if self._observation_cancelled(result, active, self._clock()):
                return False
            provisional = active and self._wake.unused_probe(
                self._selection_choice, self._command_issued
            )
        if provisional and (
            matches(result, True) or result.status == Status.UNAVAILABLE
        ):
            if not self._change_handoff(False):
                return False
        if result.status in {Status.PHYSICAL, Status.SIGNAL_ONLY}:
            self._usable = True
        if (
            self._selected is not None
            and not matches(result, active)
            and self._usable
            and not (active and self._selection_choice == "signal_cec" and wake is None)
            and result.status != Status.CANCELLED
        ):
            result = self._request_power(active)
        if active and self._selection_choice == "signal_cec":
            result = self._signal_wake(result, wake)
        return self._readiness(result, active, settings.display_wake_delay_seconds)

    def _signal_wake(self, signal, wake):
        # Signal stays selected through the entire handshake. A fresh route
        # check is part of every managed request and subsequent observation.
        if wake is None and signal.status == Status.SIGNAL_ONLY:
            return replace(signal, status=Status.DEGRADED, reason=Reason.AWAITING_SLEEP)
        if not matches(signal, True):
            return signal
        if wake.signal_only:
            if self._policy.display_power_backend != "signal":
                return replace(
                    signal, status=Status.DEGRADED, reason=Reason.AWAITING_SLEEP
                )
            return signal
        if self._provisioning is None:
            return replace(signal, status=Status.DEGRADED, reason=Reason.NOT_CONFIGURED)
        report = self._reconcile_cec_wake(wake)
        current = self._call(self._selected, "observe")
        return signal_readiness(current, report)

    def _request_power(self, active):
        if not active and self._selection_choice == "signal_cec" and self._controls:
            while not self._controls.hidden.wait(0.05):
                if self._cancelled():
                    return PowerResult(Kind.SIGNAL, Status.CANCELLED, Reason.CANCELLED)
        if active and self._selected.kind == Kind.CEC:
            return self._request_cec_wake()
        if self._selected.kind == Kind.SIGNAL:
            with self._lock:
                self._wake.handoff = "wake"
                if not active:
                    self._status = replace(self._status, signal_sleep_owned=True)
        with self._lock:
            self._command_issued = True
            self._wake.pending = active
        return self._call(self._selected, "request_on" if active else "request_off")

    def _readiness(self, result, active, wake_delay):
        matched = matches(result, active)
        signal = result.backend == Kind.SIGNAL
        with self._lock:
            now = self._clock()
            if self._observation_cancelled(result, active, now):
                return False
            self._status = self._status.observed(result)
            signal_owned = self._status.signal_sleep_owned
            wake = self._wake.cec
            if active and matched and wake is not None:
                self._usable = True
            if self._wake.waiting(self._status, matched, now, wake_delay):
                self._status = replace(
                    self._status, state="starting", reason="wake_delay"
                )
                return None
        if signal and active and matched and self._policy.compatibility_handoff:
            self._change_handoff(False, wake)
        with self._lock:
            if self._pass_cancelled(self._clock()):
                self._wake.verified_at = None
                return False
            if active and matched:
                if self._wake.complete(signal):
                    self._selection_choice = "signal"
                    self._status = replace(self._status, active_backend=Kind.SIGNAL)
            if signal and active and matched:
                self._wake.handoff = None
                signal_owned = False
            self._status = replace(
                self._status,
                state="ready" if matched else "degraded",
                reason=result.reason,
                signal_sleep_owned=signal_owned,
            )
            return matched

    def _settings_failed(self, generation, reason):
        logging.getLogger(__name__).warning("Panel policy failure: %s", reason)
        with self._lock:
            self._wake.verified_at = None
        self._publish(generation=generation, state="degraded", reason=reason)
        self._settle(generation, Outcome.DEGRADED)

    def _tick(self):
        self._deadline = self._clock() + POLL_SECONDS
        with self._lock:
            generation = self._generation
        try:
            settings = get_display_power_settings(self.database)
        except Exception as error:
            return self._settings_failed(generation, _storage_reason("settings", error))
        self._policy = settings
        self._publish(configured_backend=settings.display_power_backend)
        with self._lock:
            generation, active = self._generation, self._status.operating_active
            if not settings.compatibility_handoff:
                # A previous return may have committed without acknowledgement.
                self._wake.unused_reservation = False
            retry = self._wake.unused_reservation
        self._pass_generation = generation
        try:
            if retry:
                if not self._change_handoff(False, retry=True):
                    return
                settings = self._policy
            if self._provisioning is not None:
                self._call(self._provisioning, "reconcile_claim")
            if active is None:
                return
            ready = (
                None
                if self._provisioning is not None and self._cancelled()
                else self._reconcile(active, settings)
            )
        except _HandoffUnavailable as error:
            return self._settings_failed(generation, str(error))
        if self._cancelled():
            if self._clock() >= self._deadline:
                with self._lock:
                    self._wake.verified_at = None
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
                if self._wake.verified_at is not None:
                    return self._wake.verified_at + settings.display_wake_delay_seconds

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
                poll_deadline = started + POLL_SECONDS
                self._wait(
                    poll_deadline
                    if wake_deadline is None
                    else min(poll_deadline, wake_deadline)
                )
        except BaseException:
            self._fatal("worker_failed")
        finally:
            self._publish(state="stopped")
            self._settle(
                self._generation,
                Outcome.CLEANUP_FAILED if self.failure else Outcome.STOPPED,
            )
