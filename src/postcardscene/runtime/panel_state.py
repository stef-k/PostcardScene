"""Panel intent outcomes and the status-only observation contract."""

import sqlite3
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal

from postcardscene.power import Kind, PowerResult, Reason, State, Status, Transmission


def storage_reason(stage, error):
    code = getattr(getattr(error, "orig", error), "sqlite_errorcode", 0)
    if code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return stage + "_busy"
    return stage + "_unavailable"


def intent_notification(result, previous, outcome, changed):
    """Future callbacks can reenter the coordinator. Dispatch outside locks."""

    def notify():
        if outcome is not None:
            result.set_result(outcome)
        else:
            if previous is not None:
                previous.set_result(Outcome.SUPERSEDED)
            changed.set()

    return notify


class Outcome(StrEnum):
    READY = "ready"
    DEGRADED = "degraded"
    SUPERSEDED = "superseded"
    STOPPED = "stopped"
    CLEANUP_FAILED = "cleanup_failed"


@dataclass(frozen=True)
class PanelStatus:
    def transition(self, active):
        return replace(
            self,
            state="starting",
            operating_active=active,
            reason=self.reason
            if self.operating_active == active
            else Reason.UNAVAILABLE,
        )

    state: Literal["starting", "ready", "degraded", "stopping", "stopped", "error"] = (
        "starting"
    )
    configured_backend: Literal["auto", "cec", "ddc", "signal", "signal_cec"] = "auto"
    active_backend: Kind | Literal["signal_cec"] | None = None
    operating_active: bool | None = True
    signal_sleep_owned: bool = False
    physical: State = State.UNKNOWN
    signal: State = State.UNKNOWN
    evidence: Literal["physical", "signal_only", "cec_report", "none"] = "none"
    reason: (
        Reason
        | Literal[
            "settings_unavailable",
            "settings_busy",
            "acquire_busy",
            "discharge_busy",
            "acquire_unavailable",
            "discharge_unavailable",
            "wake_delay",
        ]
    ) = Reason.UNAVAILABLE

    def pending(self, kind):
        return replace(
            self,
            active_backend=kind,
            state="starting",
            reason=Reason.UNAVAILABLE,
            physical=State.UNKNOWN,
            signal=State.UNKNOWN,
            evidence="none",
        )

    def contradicted_by(self, result):
        """Check each capability against its own part of the last snapshot."""
        if self.state != "ready" and self.evidence == "none":
            return False
        if not matches(result, self.operating_active):
            return True
        if result.backend == Kind.SIGNAL:
            return result.signal != self.signal
        return result.physical != self.physical

    def observed(self, result):
        evidence = result.evidence
        if self.active_backend == "signal_cec" and result.physical != State.UNKNOWN:
            evidence = "cec_report"
        return replace(
            self, physical=result.physical, signal=result.signal, evidence=evidence
        )


def matches(result, active):
    wanted = State.ON if active else State.OFF
    return (result.status == Status.PHYSICAL and result.physical == wanted) or (
        result.status == Status.SIGNAL_ONLY and result.signal == wanted
    )


def signal_readiness(signal, report):
    """Preserve both observations even when one prevents Active release."""
    if not matches(signal, True):
        status, reason = Status.DEGRADED, signal.reason
        if signal.status == Status.SIGNAL_ONLY:
            reason = Reason.MISMATCH
    elif not matches(report, True):
        status = Status.DEGRADED
        reason = Reason.MISMATCH if report.status == Status.PHYSICAL else report.reason
    else:
        status, reason = Status.SIGNAL_ONLY, Reason.CONFIRMED
    return replace(signal, status=status, reason=reason, physical=report.physical)


@dataclass
class CecWake:
    # Identity stays fixed across repeated Active submissions, but not Sleep.
    # No attempt is retained until the send could have reached the bus.
    attempt: PowerResult | None = None
    completed: bool = False
    signal_only: bool | None = None

    def evidence(self, result):
        """A later On report cannot repair failed or uncertain transmission."""
        if (
            self.attempt is not None
            and self.attempt.transmission != Transmission.SENT
            and result.status not in {Status.CANCELLED, Status.CLEANUP_FAILED}
        ):
            return replace(result, status=Status.DEGRADED, reason=self.attempt.reason)
        return result


@dataclass
class WakeState:
    """Continuous-owner transition evidence, changed under the panel intent lock."""

    handoff: Literal["startup", "wake"] | None = None
    unused_reservation: bool = False
    verified_sleep: bool = False
    pending: bool = False
    verified_at: float | None = None
    cec: CecWake | None = None

    def unused_probe(self, applied, issued):
        return (
            applied == "signal_cec"
            and self.handoff != "wake"
            and self.cec is None
            and not issued
        )

    def consume_discharge(self, wake, applied, issued, retry):
        """Consume this Active pass's definitive probe or verified wake evidence."""
        if wake is None:
            if not self.unused_probe(applied, issued) or (
                retry and not self.unused_reservation
            ):
                return False
        elif self.cec is not wake or (not wake.completed and self.verified_at is None):
            return False
        self.unused_reservation = False
        self.verified_at = None
        return True

    def hold_signal_for_sleep(self, status):
        # Called under the intent lock, so a reversal cannot open a gap
        # between a sleep intent and the panel's next readback.
        if status.operating_active is False:
            self.unused_reservation = False
            self.verified_at = None
            if status.active_backend in {None, Kind.SIGNAL, "signal_cec"}:
                self.handoff = "wake"

    def observe(self, result, active, applied, cancelled):
        # Invalidate timing evidence even when the pass can no longer publish.
        # The handoff itself is not evidence and must survive the cancellation.
        if not active or cancelled or not matches(result, True):
            self.verified_at = None
            if (
                active
                and result.backend == Kind.SIGNAL
                and result.reason != Reason.AWAITING_SLEEP
            ):
                # Definitive unavailability alone does not acquire wake authority.
                uncertain = applied == "signal_cec" and result.status == Status.DEGRADED
                startup = (
                    self.handoff == "startup" and result.status != Status.UNAVAILABLE
                )
                if matches(result, False) or uncertain or startup:
                    self.handoff = "wake"

    def transition(self, active, selected):
        armed = self.verified_sleep or (
            selected is not None
            and selected.kind == Kind.CEC
            and selected.route_established
        )
        self.cec = CecWake() if active and armed else None
        self.verified_sleep = False

    def for_pass(self, active, applied, settings):
        """Elect Signal-only recovery once, before the edge can dispatch CEC."""
        if not active:
            return None
        if self.cec and applied == "signal_cec" and self.cec.signal_only is None:
            self.cec.signal_only = settings.display_power_backend == "signal"
        return self.cec

    def can_replace(self, status, applied, issued, settings, result, active):
        """Keep pending signal and durable obligations with their current owner."""
        if self.pending or status.signal_sleep_owned or settings.compatibility_handoff:
            return False
        if not active and applied == "signal_cec":
            return False
        choice = settings.display_power_backend
        if result.backend == Kind.SIGNAL:
            return self.can_replace_signal(applied, choice, result, active, issued)
        return (not issued or (active and matches(result, True))) and (
            choice != applied
            or (choice == "auto" and not issued and result.status == Status.UNAVAILABLE)
        )

    def can_replace_signal(self, applied, choice, result, active, issued):
        """Evaluate Signal selection only after excluding durable and pending holds."""
        if self.handoff == "wake" or matches(result, False):
            return False
        if applied == "signal_cec":
            if self.cec is None:
                return (
                    active
                    and not issued
                    and choice in {"cec", "ddc", "signal"}
                    and (result.status == Status.UNAVAILABLE or matches(result, True))
                )
            if not self.cec.completed:
                return False
        unavailable = not issued and result.status == Status.UNAVAILABLE
        if self.handoff == "startup":
            return active and unavailable and choice not in {"auto", applied}
        if choice == applied:
            return choice == "auto" and unavailable
        return not issued or (active and matches(result, True))

    def waiting(self, status, matched, now, delay):
        if not status.operating_active:
            # HPD loss after verified Off does not erase the continuous Sleep edge.
            if status.active_backend == "signal_cec" and matched:
                self.verified_sleep = True
            self.pending = False
            return False
        signal = status.active_backend in {Kind.SIGNAL, "signal_cec"}
        if not matched or not (
            self.pending
            or (self.cec and not self.cec.completed)
            or (signal and (status.signal_sleep_owned or self.handoff == "wake"))
        ):
            return False
        if signal:
            self.pending = True
        if self.verified_at is None:
            self.verified_at = now
        return now < self.verified_at + delay

    def complete(self, signal):
        """Retain combined send evidence until Sleep. Return whether Signal took over."""
        self.verified_at = None
        self.pending = False
        if signal and self.cec and not self.cec.signal_only:
            self.cec.completed = True
            return False
        signal_exit = signal and self.cec is not None
        self.cec = None
        return signal_exit
