"""One observation per current revision. Only monotonic time controls eligibility."""

from dataclasses import dataclass

from .records import Saved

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
        earliest = now if self.started is None else max(now, self.started + 60)
        self.due = min(self.due, max(self.embargo, earliest))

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
            if remaining:
                state = (
                    "fresh" if age < self.interval and self.reason == "ok" else "stale"
                )
        due = utc + max(0, self.due - now)
        return dict(
            state=state,
            iid=self.iid if remaining else None,
            age=None if self.observed is None else now - self.observed,
            overdue=max(0, now - self.due),
            remaining=remaining,
            reason=self.reason,
            attempt=self.attempted,
            success=self.succeeded,
            next=due if due < 253402214400 else None,
        )


class Placement:
    """Visible, generation-bound local reader for the presentation owner.

    Tick from the owning presentation loop. The callback replaces only this
    placement, or clears it on expiry, invalidation or a failed local read.
    """

    def __init__(self, source, generation):
        self.identity = source.instance, source.revision
        self.generation = generation
        self.poll_at = 0
        self.expires = 0
        self.value = None

    def tick(self, owner, current, reveal):
        import time

        now = time.monotonic()
        if current() != self.generation:
            return
        if now < self.poll_at and (self.value is None or now < self.expires):
            return
        self.poll_at = now + 1
        data = owner.local(*self.identity)
        self.expires = now + data["remaining"] if data else now
        value = None
        if data and self.expires > time.monotonic():
            if "weather" in data:
                value = (data["state"], data["weather"], data["receipt"])
            else:
                value = (data["state"], data["iid"])
        if value != self.value and current() == self.generation:
            self.value = value
            reveal(value)
