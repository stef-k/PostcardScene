"""Local observations and origin-wide quota holds for news and public data."""

import json
import secrets
from dataclasses import dataclass, field

from .cache import Entry


@dataclass
class Observation(Entry):
    content: dict | None = None
    validators: dict = field(default_factory=dict)
    receipt: str = ""
    conditional: bool = False
    age_clock: float = 0
    age_utc: float = 0

    def discard(self):
        super().discard()
        self.content = None
        self.validators.clear()

    def expire(self, now, utc):
        if self.observed is None:
            return
        if now - self.observed >= 3 * self.interval:
            self.discard()
            return
        if "titles" not in self.content:
            return
        self.age_utc = max(utc, self.age_utc + max(0, now - self.age_clock))
        self.age_clock = now
        days = self.saved.config["days"]
        titles = self.content["titles"]
        if days:
            eligible = [t for t in titles if t["date"] + days * 86400 > self.age_utc]
            if len(eligible) != len(titles):
                self.content["expired"] += len(titles) - len(eligible)
                self.content["titles"] = eligible
                self.receipt = secrets.token_hex(16)
                self.validators.clear()
        if (
            self.content["future"] is not None
            and self.content["future"] <= self.age_utc
        ):
            self.validators.clear()

    def request(self, now, utc):
        self.expire(now, utc)
        self.conditional = bool(self.validators)
        return self.saved.config | dict(validators=self.validators.copy())

    def complete(self, result, now, utc):
        self.expire(now, utc)
        if result.get("reset"):
            self.validators.clear()
        if result["reason"] == "unchanged":
            if self.content is None or not self.conditional:
                self.validators.clear()
                result = dict(reason="invalid")
            else:
                result = dict(reason="ok")
        elif result["reason"] == "ok":
            self.content = result["content"]
            self.validators = result["validators"].copy()
            self.age_clock, self.age_utc = now, utc
        if result["reason"] == "ok":
            self.receipt = secrets.token_hex(16)
        super().complete(result | dict(iid=None), now, utc)
        self.expire(now, utc)

    def snapshot(self, now, utc):
        data = super().snapshot(now, utc)
        if self.content is not None and data["remaining"]:
            fresh = (
                max(0, self.interval - (now - self.observed))
                if data["state"] == "fresh"
                else 0
            )
            remaining = data["remaining"]
            content = self.content
            if content.get("titles") and self.saved.config["days"]:
                effective = max(utc, self.age_utc + max(0, now - self.age_clock))
                titles = [
                    t
                    for t in content["titles"]
                    if t["date"] + self.saved.config["days"] * 86400 > effective
                ]
                content = content | dict(
                    titles=titles,
                    expired=content["expired"] + len(content["titles"]) - len(titles),
                )
                if titles:
                    remaining = min(
                        remaining,
                        min(t["date"] for t in titles)
                        + self.saved.config["days"] * 86400
                        - effective,
                    )
            data.update(
                content=content,
                credit=self.saved.config["credit"],
                receipt=self.receipt,
                fresh=fresh,
                remaining=remaining,
            )
        return data


class Holds:
    def __init__(self):
        self.origins = {}

    def wait(self, url, now, testing=False):
        self.origins = {k: v for k, v in self.origins.items() if max(v) > now}
        if url not in self.origins and len(self.origins) >= 64:
            return 60
        due, test = self.origins.get(url, (0, 0))
        return max(0, due - now, test - now if testing else 0)

    def start(self, url, now, testing):
        due, test = self.origins.get(url, (0, 0))
        self.origins[url] = (due, max(test, now + 60) if testing else test)

    def hold(self, url, now, delay):
        due, test = self.origins.get(url, (0, 0))
        self.origins[url] = (max(due, now + delay), test)


@dataclass(frozen=True)
class Published:
    """Immutable wire-safe values. Each projection owns its decoded containers."""

    revision: str
    made: float
    effective: float
    payload: bytes

    def project(self, saved, now, utc):
        value = json.loads(self.payload)
        elapsed = max(0, now - self.made)
        if value["age"] is None:
            return value
        value["age"] += elapsed
        left = value["remaining"] - elapsed
        if left <= 0:
            value.pop("content", None)
            value.pop("weather", None)
            value.update(remaining=0, state="unavailable", iid=None)
            return value
        if value["age"] >= saved.config["minutes"] * 60:
            value["state"] = "stale"
        if "fresh" in value:
            value["fresh"] = max(0, value["fresh"] - elapsed)
        content = value.get("content", {})
        if content.get("titles") and saved.config["days"]:
            clock = max(utc, self.effective + elapsed)
            age = saved.config["days"] * 86400
            titles = content["titles"]
            live = [t for t in titles if t["date"] + age > clock]
            content["expired"] += len(titles) - len(live)
            content["titles"] = live
            if live:
                left = min(left, min(t["date"] for t in live) + age - clock)
        value["remaining"] = left
        return value
