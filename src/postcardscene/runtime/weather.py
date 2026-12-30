"""One-second presentation reads. No transport authority enters Canvas."""

from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.connections.records import Fault, saver_binding
from postcardscene.persistence import DatabaseError


class VisibleWeather:
    def __init__(self, owner, bindings=None):
        self.owner = owner
        self.bindings = bindings
        self.signature = None
        self.poll_at = 0

    def utility(self):
        try:
            with self.owner.database.transaction(nowait=True) as db:
                binding = saver_binding(db)
            return {0: binding}
        except (Fault, DatabaseError, SQLAlchemyError):
            return {0: None}

    def update(self, browser, url, cancelled, *, force=False):
        now = monotonic()
        if not self.owner or (not force and now < self.poll_at):
            return
        self.poll_at = now + 1
        bindings = self.bindings if self.bindings is not None else self.utility()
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
