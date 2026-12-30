"""A single expiring Show review. Network waits stay outside IPC and writers."""

import secrets
import threading
import time
from contextlib import nullcontext

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from postcardscene import domain, rich_scenes
from postcardscene.accounts import Administrator
from postcardscene.connections.records import Binding, Fault, snapshot
from postcardscene.graphics._capability import Deadline
from postcardscene.persistence import DatabaseError
from postcardscene.saved_configuration import saved_baseline
from postcardscene.settings import select_sequence

from .admission import Transfer
from .delivery import Grant
from .schedule import Schedule, graph


class Review:
    def __init__(self, runtime, fields):
        self.runtime = runtime
        self.handle = secrets.token_hex(16)
        self.owner = fields["owner"]
        self.login = fields["login"]
        self.identity = int(fields["show"])
        self.digest = fields["digest"]
        self.epoch = runtime.epoch()
        self.end = time.monotonic() + 3600
        self.expires = time.monotonic() + 3
        self.state = "checking"
        self.entries = {}
        self.pins = {}
        self.thread = threading.Thread(target=self.run, daemon=True)

    def alive(self):
        return (
            self.runtime.review is self
            and self.runtime.epoch() == self.epoch
            and time.monotonic() < min(self.end, self.expires)
        )

    def verify(self, db):
        if not self.alive():
            raise Fault("expired")
        if not db.scalar(
            select(Administrator.id).where(Administrator.session_id == self.login)
        ):
            raise Fault("expired")
        if self.digest != saved_baseline(db, self.identity, full=True)[2]:
            raise Fault("conflict")

    def load(self):
        with self.runtime.database.transaction() as db:
            self.verify(db)
            widgets = graph(db, self.identity)
            if not widgets:
                raise Fault("configuration")
            scenes = []
            for member in domain.list_sequence_memberships(db, self.identity):
                scene, ids = rich_scenes.read_scene(
                    db, domain.get_scene(db, member.scene_id)
                )
                scenes.append(
                    [
                        (k, layer["widget"]["kind"])
                        for k, layer in zip(ids, scene["layers"], strict=True)
                        if k in widgets
                    ]
                )
            sources = {}
            for key in widgets:
                source = domain.get_source(db, domain.get_widget(db, key).source_id)
                saved = snapshot(source, db.get(Binding, source.id))
                saved.authorize(self.runtime.grants)
                sources[saved.instance] = saved
        with self.runtime.lock:
            if not self.alive():
                raise Fault("expired")
            for key, saved in sources.items():
                items = tuple(
                    dict.fromkeys(i for i in widgets.values() if i.instance == key)
                )
                self.entries[key] = Schedule(
                    saved, items, self.runtime.pages, time.monotonic()
                )
        return widgets, scenes

    def complete(self):
        ready = True
        for entry in self.entries.values():
            for item, timer in entry.timers.items():
                if timer.reason == "pending":
                    ready = False
                    continue
                value = entry.membership.current.get(item)
                if timer.reason != "ok" or not value or not value.index.count:
                    raise Fault("unavailable")
                self.end = min(self.end, value.expires)
                self.pins[item] = value.generation
                timer.due = float("inf")
        return ready

    def samples(self, item, kind):
        entry = self.entries[item.instance]
        value = entry.membership.current[item]
        after = None
        for _ in range(rich_scenes.STILLS.get(kind, 1)):
            row = value.index.choose(after=after, wrap=False)
            if not row:
                break
            key, w, h = row
            if kind == "portrait_image_pair" and after and w >= h:
                break
            yield Grant(entry.saved, item, key, value.generation, value.expires)
            if kind == "portrait_image_pair" and w >= h:
                break
            after = key

    def check_scene(self, scene, widgets):
        deadline = Deadline(8, lambda: not self.alive())
        remaining = 24000000
        for key, kind in scene:
            item = widgets[key]
            for grant in self.samples(item, kind):
                now = time.monotonic()
                self.end = min(self.end, now + 60)
                job = Transfer(
                    grant, min(deadline.end, now + (8 if kind == "video" else 3))
                )
                try:
                    result = job.result(deadline)
                    if not result:
                        raise Fault("unavailable")
                    if kind != "video":
                        remaining -= result[1] * result[2]
                        if remaining < 0:
                            raise Fault("capacity")
                finally:
                    job.close()

    def run(self):
        try:
            widgets, scenes = self.load()
            while self.alive():
                with self.runtime.lock:
                    if self.complete():
                        break
                time.sleep(0.1)
            if not self.alive():
                return
            for scene in scenes:
                self.check_scene(scene, widgets)
            with self.runtime.lock:
                if self.alive() and self.complete():
                    self.state = "ready"
        except Fault as error:
            self.state = str(error)
        except Exception:
            self.state = "unavailable"

    def commit(self):
        runtime = self.runtime
        admission = (
            runtime.schedule.connection_admission()
            if runtime.schedule
            else nullcontext(0)
        )
        if self.state != "ready":
            raise Fault("expired")
        try:
            with (
                admission as epoch,
                runtime.database.transaction(write=True, nowait=True) as db,
            ):
                if epoch != self.epoch:
                    raise Fault("sleep")
                if not db.scalar(
                    select(Administrator.id).where(
                        Administrator.session_id == self.login
                    )
                ):
                    raise Fault("expired")
                if self.digest != saved_baseline(db, self.identity, full=True)[2]:
                    raise Fault("conflict")
                for item, generation in self.pins.items():
                    entry = self.entries[item.instance]
                    entry.saved.authorize(runtime.grants)
                    value = entry.membership.current.get(item)
                    if not value or value.generation != generation:
                        raise Fault("conflict")
                if (
                    time.monotonic() >= min(self.end, self.expires)
                    or runtime.stop_event.is_set()
                ):
                    raise Fault("expired")
                select_sequence(db, self.identity, reviewed_rich=True)
        except (DatabaseError, SQLAlchemyError):
            raise Fault("storage") from None


def command(runtime, fields):
    review = runtime.review
    if runtime.epoch() is None:
        raise Fault("sleep")
    op = fields["action"]
    if op == "start":
        if review:
            raise Fault("busy")
        review = runtime.review = Review(runtime, fields)
        review.thread.start()
        return dict(handle=review.handle)
    if (
        not review
        or not review.alive()
        or any(
            fields[k] != getattr(review, k)
            for k in ("owner", "handle", "login", "digest")
        )
    ):
        raise Fault("expired")
    if op == "cancel":
        review.expires = 0
        return dict(state="cancelled")
    if op == "confirm":
        review.commit()
        review.expires = 0
        return dict(state="saved")
    if review.state not in ("checking", "ready"):
        review.expires = 0
        raise Fault(review.state)
    review.expires = time.monotonic() + 3
    return dict(
        state=review.state, remaining=max(0, int(review.end - time.monotonic()))
    )


def maintain(runtime):
    review = runtime.review
    if not review or review.alive():
        return
    for key in review.entries:
        job = runtime.jobs.get("@" + key)
        if job:
            job.cancel.set()
    if not review.thread.is_alive():
        for entry in review.entries.values():
            entry.discard()
        runtime.review = None
