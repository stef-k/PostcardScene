"""One-second presentation reads. No transport authority enters Canvas."""

from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from postcardscene import saver
from postcardscene.connections import weather
from postcardscene.connections.records import Fault
from postcardscene.connections.rounds import WeatherEntry
from postcardscene.persistence import DatabaseError


class UtilityView:
    def __init__(self, database, owner):
        self.database = database
        self.owner = owner
        self.poll_at = 0
        self.retry = False

    def settings(self):
        try:
            with self.database.transaction(nowait=True) as db:
                return saver.snapshot(db)
        except (DatabaseError, SQLAlchemyError):
            if not self.retry:
                raise BlockingIOError from None
            return dict(rows=saver.DEFAULT, revision=None)
        except (ValueError, TypeError):
            return dict(rows=saver.DEFAULT, revision=None)

    def current_receipts(self, packets):
        """Fence the whole local round against intervening refusal or replacement."""
        if not self.owner.lock.acquire(False):
            if not self.retry:
                raise BlockingIOError
            return {}
        try:
            if self.owner.epoch() is None:
                return {}
            valid = {}
            for key, packet in packets.items():
                entry = self.owner.entries.get(key[:64])
                if (
                    not isinstance(entry, WeatherEntry)
                    or entry.saved.revision != key[64:]
                ):
                    continue
                if (
                    entry.observed != packet["receipt"]
                    or entry.weather != packet["weather"]
                ):
                    continue
                if entry.weather["supplier"] == weather.PIRATE:
                    try:
                        entry.saved.secret()
                    except Fault:
                        continue
                if entry.reason != "ok":
                    packet["fresh"] = 0
                valid[key] = packet
            return valid
        finally:
            self.owner.lock.release()

    def update(self, browser, cancelled):
        now = monotonic()
        if now < self.poll_at or cancelled():
            return
        self.poll_at = now + 1
        try:
            self.publish(browser, cancelled, now)
        except BlockingIOError:
            # Yield once to a concurrent scan. Never renew the previous authority lease.
            self.retry = True
            self.poll_at = now + 0.075
        else:
            self.retry = False

    def publish(self, browser, cancelled, now):
        view = self.settings()
        packets = {}
        for row in view["rows"]:
            key = row.get("binding")
            if key and self.owner and not cancelled():
                data = self.owner.local(key[:64], key[64:], report_busy=not self.retry)
                if data and data.get("weather"):
                    packets[key] = {
                        k: data[k] for k in ("weather", "fresh", "remaining", "receipt")
                    }
        # Never attach a result to a replacement, including a rename or review hold.
        current = self.settings()
        if current["revision"] != view["revision"]:
            packets.clear()
        elif packets:
            packets = self.current_receipts(packets)
        for row in current["rows"]:
            row.pop("name", None)
            row["packet"] = packets.get(row.get("binding"))
        if not cancelled():
            browser.weather(None, current, now, cancelled=cancelled)


class VisibleWeather:
    def __init__(self, owner, bindings):
        self.owner = owner
        self.bindings = bindings
        self.signature = None
        self.poll_at = 0

    def update(self, browser, url, cancelled, *, force=False):
        now = monotonic()
        if not self.owner or (not force and now < self.poll_at):
            return
        self.poll_at = now + 1
        bindings = self.bindings
        packets = {}
        reads = {}
        for i, key in bindings.items():
            if key and key[:2] not in reads:
                reads[key[:2]] = self.owner.local(*key[:2])
            data = reads.get(key[:2]) if key else None
            packets[i] = (
                dict(
                    weather=data["weather"],
                    remaining=data["remaining"],
                    fresh=data["fresh"],
                    receipt=data["receipt"],
                    units=key[2],
                )
                if data and data.get("weather")
                else None
            )
        signature = [
            (i, bindings[i], p and (p["receipt"], p["fresh"] > 0))
            for i, p in packets.items()
        ]
        if signature == self.signature or not packets:
            return
        if self.signature is not None or any(packets.values()):
            browser.weather(url, packets, now, cancelled=cancelled)
        self.signature = signature
