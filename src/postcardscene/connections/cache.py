"""One observation per current revision. Only monotonic time controls eligibility."""

from dataclasses import dataclass

from .records import Fault, Saved

TRANSIENT = {"timeout", "network", "server", "dns", "limit", "invalid", "size", "type"}


@dataclass
class Entry:
    saved: Saved
    due: float
    started: float | None = None
    attempted: float | None = None
    succeeded: float | None = None
    observed: float | None = None
    iid: int | None = None
    reason: str = "pending"
    failures: int = 0
    embargo: float = 0

    @property
    def interval(self):
        return self.saved.config["minutes"] * 60

    def retry(self, now):
        if self.started is not None and now < max(self.embargo, self.started + 60):
            raise Fault("wait")
        self.due = min(self.due, now)

    def complete(self, result, now, utc):
        self.reason = result["reason"]
        if self.reason == "ok":
            self.iid = result["iid"]
            self.observed = now
            self.succeeded = utc
            self.due = now + self.interval
            self.failures = 0
            self.embargo = 0
        elif self.reason in TRANSIENT:
            self.embargo = now + result.get("delay", 0)
            wait = min(self.interval, 3600, 60 << min(self.failures, 6))
            self.due = max(now + wait, self.embargo)
            self.failures += 1
        else:
            self.due = float("inf")
            self.discard()

    def discard(self):
        self.observed = None
        self.iid = None

    def snapshot(self, now, utc):
        remaining = 0
        state = "unavailable"
        if self.observed is not None:
            age = now - self.observed
            remaining = max(0, 3 * self.interval - age)
            if not remaining:
                self.discard()
            else:
                state = (
                    "fresh" if age < self.interval and self.reason == "ok" else "stale"
                )
        due = utc + max(0, self.due - now)
        return dict(
            state=state,
            iid=self.iid,
            remaining=remaining,
            reason=self.reason,
            attempt=self.attempted,
            success=self.succeeded,
            next=due if due < 253402214400 else None,
        )
