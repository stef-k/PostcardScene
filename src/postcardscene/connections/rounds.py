"""Weather admission is appliance-wide. Recovery belongs to one Source revision."""

from collections import deque
from dataclasses import dataclass, field
from math import inf

from .cache import TRANSIENT, Entry
from .records import Fault
from .weather import PIRATE


class Budget:
    def __init__(self):
        self.starts = deque()
        self.pirate = deque()
        self.blocked = {}
        self.busy = False

    def eligible(self, member, now, interactive=False):
        for history in self.starts, self.pirate:
            while history and history[0] <= now - 3600:
                history.popleft()
        due = self.blocked.get(member, 0)
        for history, cap, seconds in [
            (self.starts, 50 if interactive else 60, 60),
            (self.starts, 200 if interactive else 250, 3600),
            (self.pirate, 10 if interactive else 12, 3600),
        ]:
            if history is self.pirate and member != PIRATE:
                continue
            if len(history) >= cap:
                due = max(due, history[-cap] + seconds)
        return due

    def charge(self, member, now):
        self.starts.append(now)
        if member == PIRATE:
            self.busy = True
            self.pirate.append(now)

    def finish(self, member, result, now):
        if member == PIRATE:
            self.busy = False
        delay = max(result.get("delay", 0), 60 if result["reason"] == "limit" else 0)
        self.blocked[member] = max(self.blocked.get(member, 0), now + delay)


@dataclass
class Member:
    reason: str = "pending"
    failures: int = 0
    retry_at: float = 0
    hold: float = 0


@dataclass
class WeatherEntry(Entry):
    budget: Budget = field(default_factory=Budget)
    members: dict = field(init=False)
    weather: dict | None = None
    tried: list = field(default_factory=list)
    round_epoch: int | None = None

    def __post_init__(self):
        self.members = {name: Member() for name in self.saved.config["providers"]}

    def discard(self):
        super().discard()
        self.weather = None

    def retry(self, now):
        if self.reason in ("configuration", "credential", "approval", "review"):
            raise Fault(self.reason)
        if self.tried:
            return
        super().retry(now)
        for member in self.members.values():
            member.retry_at = 0

    def eligible(self, name, now):
        m = self.members[name]
        return max(m.retry_at, m.hold, self.budget.eligible(name, now))

    def next_leg(self, now, epoch):
        if self.round_epoch != epoch:
            self.tried.clear()
            self.round_epoch = epoch
        order = list(self.members)
        start = order.index(self.tried[-1]) + 1 if self.tried else 0
        for name in order[start:]:
            if self.eligible(name, now) > now:
                continue
            if name == PIRATE and self.budget.busy:
                return None
            self.tried.append(name)
            return name
        self.tried.clear()
        self.due = min(self.eligible(name, now) for name in self.members)
        return None

    def complete(self, result, now, utc):
        self.reason = result["reason"]
        if not self.tried or self.reason in (
            "configuration",
            "credential",
            "approval",
            "conflict",
            "review",
        ):
            self.discard()
            self.due = inf
            self.tried.clear()
            return
        name = self.tried[-1]
        m = self.members[name]
        m.reason = self.reason
        if self.reason == "ok":
            self.weather = result["weather"]
            self.observed = now
            self.succeeded = utc
            self.due = now + self.interval
            m.failures = m.retry_at = 0
            primary = next(iter(self.members))
            if name == primary:
                m.hold = 0
            elif not self.members[primary].hold or primary in self.tried:
                self.members[primary].hold = now + 2 * self.interval
            self.tried.clear()
        elif self.reason in TRANSIENT:
            m.retry_at = now + min(self.interval, 60 << min(m.failures, 6))
            m.failures += 1
        else:
            m.retry_at = inf
            if self.weather and self.weather["supplier"] == name:
                self.discard()

    def confirm(self, revision, packet):
        """Reject a superseded local receipt even if the temperature is identical."""
        if (
            self.saved.revision != revision
            or self.observed != packet["receipt"]
            or self.weather != packet["weather"]
        ):
            return False
        if self.weather["supplier"] == PIRATE:
            try:
                self.saved.secret()
            except Fault:
                return False
        if self.reason != "ok":
            packet["fresh"] = 0
        return True

    def snapshot(self, now, utc):
        data = super().snapshot(now, utc)

        def deadline(name):
            due = utc + max(0, self.eligible(name, now) - now)
            return due if due < 253402214400 else None

        next_at = max(self.due, min(self.eligible(k, now) for k in self.members))
        due = utc + max(0, next_at - now)
        data["next"] = due if due < 253402214400 else None
        return data | dict(
            weather=self.weather,
            receipt=self.observed,
            fresh=max(0, data["remaining"] - 2 * self.interval)
            if data["state"] == "fresh"
            else 0,
            members={
                k: dict(reason=m.reason, next=deadline(k))
                for k, m in self.members.items()
            },
        )
