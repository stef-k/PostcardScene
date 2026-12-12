"""Panel intent outcomes and the status-only observation contract."""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal

from postcardscene.power import Kind, Reason, State, Status


class Outcome(StrEnum):
    READY = "ready"
    DEGRADED = "degraded"
    SUPERSEDED = "superseded"
    STOPPED = "stopped"
    CLEANUP_FAILED = "cleanup_failed"


@dataclass(frozen=True)
class PanelStatus:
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
    reason: Reason | Literal["settings_unavailable", "wake_delay"] = Reason.UNAVAILABLE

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
