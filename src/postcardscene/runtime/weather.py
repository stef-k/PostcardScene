"""Resolve a complete local view once the trusted document sender is writable."""

from contextlib import nullcontext
from time import monotonic

from sqlalchemy.exc import SQLAlchemyError

from postcardscene import saver
from postcardscene.persistence import DatabaseError
from postcardscene.playback_configuration import Eligibility, read_active_sequence

from . import panels


def admitted(database, owner, cancelled, project):
    try:
        with database.transaction(write=True, nowait=True) as db:
            if not owner:
                return project(db, None)
            policy = (
                owner.schedule.connection_admission()
                if owner.schedule
                else nullcontext(0)
            )
            with getattr(owner.stop_event, "mailbox", nullcontext()):
                if cancelled() or owner.stop_event.is_set():
                    return project(None, None)
                with policy as epoch:
                    if epoch is None or not owner.observations.acquire(False):
                        return project(db, None)
                    try:
                        return project(db, owner)
                    finally:
                        owner.observations.release()
    except (DatabaseError, SQLAlchemyError, ValueError, TypeError):
        return project(None, None)


class UtilityView:
    def __init__(self, database, owner):
        self.database = database
        self.owner = owner
        self.poll_at = 0

    def project(self, db, owner):
        if db is None:
            return dict(rows=saver.DEFAULT, revision=None)
        view = saver.snapshot(db)
        keys = [row.get("binding") for row in view["rows"]]
        packets = owner.batch(db, keys) if owner else {}
        for row in view["rows"]:
            row.pop("name", None)
            data = packets.get(row.get("binding"))
            row["packet"] = None
            if data and data.get("content"):
                row["packet"] = panels.first(data, row["options"].get("mapping"))
            elif data and data.get("weather"):
                row["packet"] = {
                    k: data[k] for k in ("weather", "fresh", "remaining", "receipt")
                }
        return view

    def update(self, browser, cancelled):
        now = monotonic()
        if now < self.poll_at or cancelled():
            return
        self.poll_at = now + 1
        browser.weather(
            None,
            lambda: admitted(self.database, self.owner, cancelled, self.project),
            now,
            cancelled=cancelled,
        )


class VisibleWeather:
    def __init__(self, owner, bindings, rotation=None, step=None):
        self.rotation = rotation
        self.owner = owner
        self.bindings = bindings
        self.step = step
        self.poll_at = 0

    def update(self, browser, url, cancelled, *, force=False):
        now = monotonic()
        if not self.owner or not self.bindings or (not force and now < self.poll_at):
            return
        self.poll_at = now + 1
        browser.weather(
            url,
            lambda: admitted(self.owner.database, self.owner, cancelled, self.project),
            now,
            cancelled=cancelled,
        )

    def project(self, db, owner):
        if owner and self.step:
            step = self.step
            active = read_active_sequence(db, membership_id=step.membership_id)
            if (
                active.eligibility != Eligibility.READY
                or active.sequence.id != step.sequence_id
                or active.scene.id != step.scene_id
                or active.scene.fingerprint != step.fingerprint
            ):
                owner = None
        reads = owner.batch(db, self.keys()) if owner else {}
        packets = {}
        for i, key in self.bindings.items():
            if key and key[0] == "headlines":
                packets[i] = self.rotation.choose(
                    i, [reads.get(k) for k in key[1:] if k]
                )
            elif key and key[0] == "mapped_value":
                sample = reads.get(key[1])
                packets[i] = (
                    panels.first(sample, key[2])
                    if sample and sample.get("content")
                    else None
                )
            else:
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
        return packets

    def keys(self):
        for binding in self.bindings.values():
            if binding:
                kind, source, option = binding
                if kind == "headlines":
                    yield source
                    yield option
                elif kind == "mapped_value":
                    yield source
                else:
                    yield kind + source
