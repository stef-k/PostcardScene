"""One-second presentation reads. No transport authority enters Canvas."""

from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from postcardscene import saver
from postcardscene.connections.observations import Observation
from postcardscene.connections.rounds import WeatherEntry
from postcardscene.persistence import DatabaseError

from . import panels


def current_receipts(owner, packets):
    """Fence the whole local round against intervening refusal or replacement."""
    if not owner.lock.acquire(False):
        raise BlockingIOError
    try:
        if owner.epoch() is None:
            return {}
        return {
            key: packet
            for key, packet in packets.items()
            if packet
            and (packet.get("weather") or packet.get("content"))
            and isinstance(
                entry := owner.entries.get(key[:64]),
                (WeatherEntry, Observation),
            )
            and entry.confirm(key[64:], packet)
        }
    finally:
        owner.lock.release()


class UtilityView:
    def __init__(self, database, owner):
        self.database = database
        self.owner = owner
        self.poll_at = 0
        self.busy_until = 0

    def read(self, cancelled, *, retry_busy):
        # Share the first read transaction across the local cache lookups. No IPC.
        packets = {}
        with self.database.transaction(nowait=True) as db:
            view = saver.snapshot(db)
            for row in view["rows"]:
                key = row.get("binding")
                if key and key not in packets and self.owner and not cancelled():
                    try:
                        data = self.owner.local(key[:64], key[64:], session=db)
                    except BlockingIOError:
                        if retry_busy:
                            raise
                        continue
                    if data and data.get("content"):
                        packets[key] = data
                    elif data and data.get("weather"):
                        packets[key] = {
                            k: data[k]
                            for k in ("weather", "fresh", "remaining", "receipt")
                        }
        with self.database.transaction(nowait=True) as db:
            current = saver.snapshot(db)
        if current["revision"] != view["revision"]:
            packets.clear()
        elif packets:
            try:
                packets = current_receipts(self.owner, packets)
            except BlockingIOError:
                if retry_busy:
                    raise
                packets.clear()
        for row in current["rows"]:
            row.pop("name", None)
            data = packets.get(row.get("binding"))
            row["packet"] = (
                panels.first(data, row["options"].get("mapping"))
                if data and "content" in data
                else data
            )
        return current

    def update(self, browser, cancelled):
        now = monotonic()
        if now < self.poll_at or cancelled():
            return
        view = dict(rows=saver.DEFAULT, revision=None)
        try:
            view = self.read(
                cancelled, retry_busy=not self.busy_until or now < self.busy_until
            )
        except (DatabaseError, SQLAlchemyError, BlockingIOError):
            # Yield to the existing scan without publishing a partial view or
            # extending the previous document lease. Persistent contention fails closed.
            if not self.busy_until:
                self.busy_until = now + 0.3
            if now < self.busy_until:
                self.poll_at = now + 0.075
                return
        except (ValueError, TypeError):
            pass
        self.busy_until = 0
        self.poll_at = now + 1
        if not cancelled():
            browser.weather(None, view, now, cancelled=cancelled)


class VisibleWeather:
    def __init__(self, owner, bindings, rotation=None):
        self.rotation = rotation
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
        reads = self.samples()

        for i, key in bindings.items():
            if key and key[0] == "headlines":
                packets[i] = self.rotation.choose(
                    i, [reads.get(k) for k in key[1:] if k]
                )
                continue
            if key and key[0] == "mapped_value":
                sample = reads.get(key[1])
                packets[i] = (
                    panels.first(sample, key[2])
                    if sample and sample.get("content")
                    else None
                )
                continue
            data = reads.get(key[0] + key[1]) if key else None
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

    def samples(self):
        reads = {}
        for binding in self.bindings.values():
            if not binding:
                continue
            kind, source, option = binding
            if kind == "headlines":
                keys = (source, option)
            elif kind == "mapped_value":
                keys = (source,)
            else:
                # Weather stores instance and revision separately.
                keys = (kind + source,)
            for key in keys:
                if key and key not in reads:
                    reads[key] = self.owner.local(key[:64], key[64:])
        try:
            return current_receipts(self.owner, reads)
        except BlockingIOError:
            return {}
