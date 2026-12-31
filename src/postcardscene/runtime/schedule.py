"""Current-state schedule convergence over one bounded operating target."""

from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import Lock, Thread
from time import monotonic, monotonic_ns
from typing import Literal, Protocol

from postcardscene.operating_schedule import (
    compare_clear_override,
    evaluate_operating_schedule,
    get_operating_schedule,
    read_operating_schedule,
)

POLL_SECONDS = 15.0
JOIN_SECONDS = 5.0


class OperatingResult(StrEnum):
    APPLIED = "applied"
    UNAVAILABLE = "unavailable"
    CLEANUP_FAILED = "cleanup_failed"


class OperatingTarget(Protocol):
    """Converge within the pass's remaining seconds and observe shutdown separately.

    Ordinary exceptions mean unavailable. Uncertain ownership/cleanup MUST return
    CLEANUP_FAILED. The coordinator cannot interrupt an uncooperative callback.
    """

    def __call__(
        self,
        active: bool,
        cancelled: Callable[[], bool],
        remaining: Callable[[], float],
    ) -> OperatingResult: ...


@dataclass(frozen=True)
class ScheduleStatus:
    state: Literal["starting", "ready", "degraded", "stopping", "stopped", "error"] = (
        "starting"
    )
    observed_ns: int = field(default=0, compare=False, repr=False)
    evaluated_ns: int = field(default=0, compare=False, repr=False)
    desired_mode: str | None = None
    applied_mode: str | None = None
    generation: int = 0
    sleep_at: float | None = None
    maintenance_until: float = 0
    recovery: str = "unchecked"
    maintenance_failure: str = "none"
    desired_active: bool | None = None
    applied_active: bool | None = None
    reason: Literal[
        "schedule",
        "override",
        "schedule_disabled",
        "unavailable",
        "cleanup_failed",
        "panel",
        "configuration",
        "retirement",
        "expiry",
    ] = "unavailable"


class ScheduleWorker:
    """Start once with RuntimeHost.stop_event; join cancels within five seconds."""

    def __init__(
        self,
        database,
        target: OperatingTarget,
        stop_event,
        *,
        clock=lambda: datetime.now(UTC),
        wait=None,
        elapsed=monotonic,
    ):
        self.database = database
        self.target = target
        self.stop_event = stop_event
        self._clock = clock
        self._wait = wait or stop_event.wait
        self._elapsed = elapsed
        self._lock = Lock()
        self._status = ScheduleStatus()
        self._connection_epoch = 0
        self.maintenance = None
        self._failure = None
        self._target_unsettled = False
        self._expired_override = None
        # Preserve process exit if a target violates its bounded-call contract.
        self.thread = Thread(target=self._run, name="schedule", daemon=True)

    @property
    def status(self):
        with self._lock:
            return self._status

    @property
    def failure(self):
        with self._lock:
            return self._failure

    def _publish(self, **changes):
        with self._lock:
            if self._failure is None:
                self._status = replace(
                    self._status, observed_ns=monotonic_ns(), **changes
                )

                if not self._status.desired_active or self._status.state != "ready":
                    self._connection_epoch += 1

    @contextmanager
    def connection_admission(self):
        """Serialize only the final in-memory swap with Sleep intent."""
        with self._lock:
            s = self._status
            yield (
                self._connection_epoch
                if s.state == "ready" and s.desired_active and s.applied_active
                else None
            )

    @property
    def connection_epoch(self):
        with self.connection_admission() as epoch:
            return epoch

    def _fatal(self, reason):
        with self._lock:
            if self._failure is None:
                self._failure = reason
            self._status = replace(self._status, state="error", reason="cleanup_failed")
        self.stop_event.set()

    def start(self):
        self.thread.start()

    def request_shutdown(self):
        with self._lock:
            if self._status.state not in {"stopped", "error"}:
                self._status = replace(self._status, state="stopping")
        self.stop_event.set()

    def join(self):
        self.request_shutdown()
        self.thread.join(JOIN_SECONDS)
        if self.thread.is_alive():
            self._fatal("shutdown_timeout")
        if self.failure is not None:
            raise RuntimeError("Schedule worker failed: " + self.failure)

    def _decision(self):
        snapshot = get_operating_schedule(self.database, nowait=True)
        return snapshot, self._evaluate(snapshot)

    def _evaluate(self, snapshot):
        return evaluate_operating_schedule(
            snapshot,
            self._clock(),
            override_already_expired=snapshot.override_revision
            == self._expired_override,
        )

    def active_now(self):
        """Return the active snapshot for later comparison, without consuming it."""
        try:
            snapshot, decision = self._decision()
            return (
                snapshot
                if decision.active
                and self.active
                and decision.mode == self.status.applied_mode
                else None
            )
        except Exception:
            return None

    def still_active(self, session, expected):
        """Recheck the same authority and current time under the SQLite writer."""
        try:
            snapshot = read_operating_schedule(session)
            return (
                snapshot == expected
                and self._evaluate(snapshot).mode == self.status.applied_mode
                and self.active
            )
        except Exception:
            return False

    @property
    def active(self):
        return self.connection_epoch is not None

    def fence(self, expected, mode, apply):
        """Compare and issue only a nonblocking permission under the writer."""
        with self.database.transaction(write=True, nowait=True) as session:
            current = read_operating_schedule(session)
            if (
                current == expected
                and self._evaluate(current).mode == mode
                and not self.stop_event.is_set()
            ):
                return apply()
        return False

    def sleep_warning(self, snapshot):
        now = self._clock()
        limit = now + timedelta(seconds=120)
        minute = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
        candidates = [minute, minute + timedelta(minutes=1)]
        expiry = snapshot.override_until_utc
        if expiry and now.timestamp() < expiry <= limit.timestamp():
            candidates.append(datetime.fromtimestamp(expiry, UTC))
        for at in sorted(candidates):
            if (
                evaluate_operating_schedule(
                    snapshot,
                    at,
                    override_already_expired=snapshot.override_revision
                    == self._expired_override,
                ).mode
                == "sleep"
            ):
                return at.timestamp()
        return None

    def _tick(self, remaining):
        self._evaluate_pass(remaining)
        m = self.maintenance
        if m:
            if self.status.reason == "configuration":
                m.cancel("unavailable" if m.until else "unchecked")
            self._publish(
                maintenance_until=m.until,
                recovery=m.state,
                maintenance_failure=m.failure,
            )

    def _configuration_failed(self, evaluated_ns):
        self._publish(
            state="degraded",
            reason="configuration",
            sleep_at=None,
            evaluated_ns=evaluated_ns,
        )

    def _evaluate_pass(self, remaining):
        # A late publication from an older read must not supersede a newer
        # setup admission. Status-only publications retain this timestamp.
        evaluated_ns = monotonic_ns()
        try:
            snapshot, decision = self._decision()
            revision = snapshot.override_revision
        except Exception:
            self._configuration_failed(evaluated_ns)
            return
        # A backward clock correction does not revive this save during cleanup.
        self._expired_override = revision if decision.override_expired else None

        cleanup_unavailable = False
        if (
            decision.override_expired
            and not self.stop_event.is_set()
            and remaining() > 0
        ):
            try:
                compare_clear_override(self.database, snapshot, nowait=True)
            except Exception:
                cleanup_unavailable = True
            else:
                # Either cleared or replaced before the atomic update.
                self._expired_override = None
                try:
                    snapshot, decision = self._decision()
                except Exception:
                    self._configuration_failed(evaluated_ns)
                    return
        m = self.maintenance
        warning = self.sleep_warning(snapshot) if decision.active else None
        # No writer acquisition under the mailbox. Only Sleep can reserve.
        with m.setup.mailbox if m and decision.active else nullcontext():
            if m:
                try:
                    m.reconcile(self, snapshot, decision.mode)
                except Exception:
                    m.cancel("unavailable")
                    self._configuration_failed(evaluated_ns)
                    return
            previous = self.status
            changed = previous.desired_mode != decision.mode
            self._publish(
                sleep_at=warning,
                evaluated_ns=evaluated_ns,
                maintenance_until=m.until if m else 0,
                recovery=m.state if m else "unchecked",
                desired_active=decision.active,
                desired_mode=decision.mode,
                generation=previous.generation + int(changed),
                reason=decision.reason,
                state="starting" if changed else previous.state,
            )
        if self.stop_event.is_set():
            return
        live = getattr(self.target, "converge", None)
        if live or self._target_unsettled or self.status.applied_mode != decision.mode:
            # A partly applied transition can change an owner before failing.
            # Even a reversal to the last successful intent must reconcile it.
            self._target_unsettled = True
            try:
                if live:
                    result = live(self, snapshot, decision.mode, remaining)
                else:
                    result = self.target(
                        decision.active, self.stop_event.is_set, remaining
                    )
            except Exception:
                result = OperatingResult.UNAVAILABLE
            if result == OperatingResult.CLEANUP_FAILED:
                self._fatal("cleanup_failed")
                return
            if result != OperatingResult.APPLIED:
                self._publish(
                    state="degraded", reason=getattr(self.target, "reason", "panel")
                )
                return
            self._target_unsettled = False
            self._publish(
                applied_active=decision.active,
                applied_mode=decision.mode if not m or not m.until else None,
            )
        self._publish(
            state="degraded" if cleanup_unavailable else "ready",
            reason="expiry" if cleanup_unavailable else decision.reason,
        )

    def _run(self):
        try:
            while not self.stop_event.is_set():
                deadline = self._elapsed() + POLL_SECONDS

                def remaining():
                    return max(0.0, deadline - self._elapsed())

                self._tick(remaining)
                # Account for bounded operation time; never replay missed ticks.
                if not self.stop_event.is_set():
                    if self.maintenance:
                        self.maintenance.wait(self, remaining())
                    else:
                        self._wait(remaining())
        except BaseException:
            self._fatal("worker_failed")
        finally:
            if self.maintenance:
                self.maintenance.close()
            self._publish(state="stopped")
