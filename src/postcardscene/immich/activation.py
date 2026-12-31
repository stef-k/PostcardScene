"""A single expiring Show review. Network waits stay outside IPC and writers."""

import secrets
import threading
import time
from contextlib import nullcontext

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from postcardscene import domain, rich_review, rich_scenes
from postcardscene.accounts import Administrator
from postcardscene.connections.records import Binding, Fault, snapshot
from postcardscene.graphics._capability import Deadline
from postcardscene.image_frame_context import capture_image_source
from postcardscene.image_selection import ImageFrame, _snapshot
from postcardscene.persistence import DatabaseError
from postcardscene.rich_delivery import RichDelivery
from postcardscene.saved_configuration import saved_baseline
from postcardscene.settings import select_sequence

from .admission import Admission
from .delivery import Grant
from .schedule import Schedule, graph


def local_choices(db, key, widget, readers=None):
    source = domain.get_source(db, domain.get_widget(db, key).source_id)
    items = rich_review.choices(db, source, widget)
    if readers is not None and widget["kind"] != "video":
        for pos, item in enumerate(items):
            if item.size_bytes <= 32 << 20:
                image = _snapshot(item)
                frame = ImageFrame((image,), "contain")
                readers[key, pos] = image, capture_image_source(db, frame)
    return tuple(
        (i.relative_path, i.size_bytes, i.mtime_ns, i.display_width, i.display_height)
        for i in items
    )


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
        self.local = {}
        self.readers = {}
        self.admitted = {}
        self.positions = {}
        self.missing = {}
        self.failure = None
        self.failed_position = None
        self.thread = threading.Thread(target=self.run, daemon=True)

    def alive(self):
        return self.accepts(self.runtime.epoch())

    def accepts(self, epoch):
        return (
            self.runtime.review is self
            and epoch == self.epoch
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
                media = []
                for position, (k, layer) in enumerate(
                    zip(ids, scene["layers"], strict=True), 1
                ):
                    location = (len(scenes) + 1, position)
                    if k in widgets:
                        self.positions.setdefault(widgets[k], location)
                    w = layer["widget"]
                    if k not in widgets and w["kind"] in (*rich_scenes.STILLS, "video"):
                        self.local[k] = (w, local_choices(db, k, w, self.readers))
                    if k in widgets or k in self.local:
                        media.append((k, w["kind"], location))
                scenes.append(media)
            sources = {}
            for key in widgets:
                source = domain.get_source(db, domain.get_widget(db, key).source_id)
                saved = snapshot(source, db.get(Binding, source.id))
                self.failed_position = self.positions[widgets[key]]
                saved.authorize(self.runtime.grants)
                self.failed_position = None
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
                    self.failed_position = self.positions.get(item)
                    self.failure = timer.reason
                    if timer.reason == "ok":
                        self.failure = "no_matches" if value else "unavailable"
                    raise Fault("unavailable")
                if item not in self.pins and value.index.count < len(item.picks):
                    scene, layer = self.positions[item]
                    self.missing[f"{scene}/{layer}"] = value.index.missing_picks()
                self.end = min(self.end, value.expires)
                if self.pins.setdefault(item, value.proof) != value.proof:
                    raise Fault("conflict")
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
            yield Grant(
                entry.saved, item, key, value.generation, value.expires, self.epoch
            )
            if kind == "portrait_image_pair" and w >= h:
                break
            after = key

    def reserve_local(self, admission, key, kind, location, delivery):
        if kind == "video":
            return
        cells = self.local[key][1]
        positions = admission.admit_local(
            kind,
            [((key, i), size, w, h) for i, (_, size, _, w, h) in enumerate(cells)],
            delivery,
        )
        if not positions:
            raise Fault("capacity")
        scene, layer = location
        self.admitted[f"{scene}/{layer}"] = [
            rich_review.cell_id(cells[i]) for i in positions
        ]

    def check_scene(self, scene, widgets):
        deadline = Deadline(8, lambda: self.state != "checking" or not self.alive())
        admission = Admission(self.runtime, deadline)
        delivery = RichDelivery()
        try:
            keys = {key for key, _, _ in scene}
            readers = {k: v for k, v in self.readers.items() if k[0] in keys}
            if readers:
                delivery.prepare_local(self.runtime.policy, readers, deadline)
            videos = []
            for key, kind, location in scene:
                self.failed_position = location
                if key in self.local:
                    self.reserve_local(admission, key, kind, location, delivery)
                    continue
                with self.runtime.lock:
                    deadline.check()
                    grants = list(self.samples(widgets[key], kind))
                if not grants:
                    raise Fault("missing")
                self.end = min(self.end, time.monotonic() + 60)
                if kind == "video":
                    videos.append((location, admission.launch(grants[0], deadline.end)))
                    continue
                groups = [[g] for g in grants] if kind == "photo_strip" else [grants]
                accepted = [admission.receive(group) for group in groups]
                if not any(accepted):
                    raise Fault("unavailable")
            for location, job in videos:
                self.failed_position = location
                if not job.result(deadline, self.runtime):
                    raise Fault("unavailable")
            self.failed_position = None
        finally:
            try:
                delivery.close()
            finally:
                admission.close()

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
                if self.state == "checking" and self.alive() and self.complete():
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
                for key, (widget, expected) in self.local.items():
                    if local_choices(db, key, widget) != expected:
                        raise Fault("conflict")
                for item, proof in self.pins.items():
                    entry = self.entries[item.instance]
                    entry.saved.authorize(runtime.grants)
                    value = entry.membership.current.get(item)
                    if not value or value.proof != proof:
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
    if int(fields["show"]) != review.identity:
        raise Fault("conflict")
    if op == "plan":
        if review.state != "ready":
            raise Fault("expired")
        review.expires = time.monotonic() + 6
        return dict(admitted=review.admitted)
    if op == "confirm":
        review.commit()
        review.expires = 0
        return dict(state="saved")
    if review.state not in ("checking", "ready"):
        review.expires = 0
        if review.failed_position:
            return dict(
                state="failed",
                position=review.failed_position,
                reason=review.failure or review.state,
            )
        raise Fault(review.state)
    review.expires = time.monotonic() + 3
    return dict(
        state=review.state,
        missing=review.missing.copy() if review.state == "ready" else {},
        remaining=max(0, int(review.end - time.monotonic())),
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
