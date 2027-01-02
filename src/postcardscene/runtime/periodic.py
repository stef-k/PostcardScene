"""The Connections loop owns one periodic turn until quota and result settlement."""

import json
import time
from contextlib import contextmanager, nullcontext
from math import ceil

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.connections import data, ipc, weather
from postcardscene.connections.attempt import Attempt
from postcardscene.connections.cache import Entry
from postcardscene.connections.observations import Observation, Published
from postcardscene.connections.records import Fault, current
from postcardscene.connections.rounds import WeatherEntry
from postcardscene.persistence import DatabaseError

DB_ERRORS = (DatabaseError, SQLAlchemyError)


def scope(config):
    if config.get("kind") in data.KINDS:
        return config["origin"]
    return config["origin"], config["project"]


class Periodic:
    active = None
    last_manual = False
    waiting = None
    preference = None
    release_at = None

    def occupied(self, family):
        now = time.monotonic()
        if self.test or "" in self.jobs or (self.active and not self.active.key):
            if family != self.family:
                self.preference = family
            return True
        if (
            self.preference
            and self.preference != family
            and self.release_at is not None
            and now < self.release_at + 1
        ):
            return True
        return False

    def release(self):
        self.test = None
        self.waiting = None
        self.release_at = time.monotonic()

    @contextmanager
    def authority(self, saved, epoch):
        with self.database.transaction(write=True, nowait=True) as db:
            if saved:
                if current(db, saved.instance, saved.revision)[2] != saved:
                    raise Fault("conflict")
                saved.authorize(self.grants)
            admission = (
                self.schedule.connection_admission()
                if self.schedule
                else nullcontext(0)
            )
            with getattr(self.stop_event, "mailbox", nullcontext()), admission as live:
                if live is None or live != epoch or self.stop_event.is_set():
                    raise Fault("sleep")
                yield

    def limit(self, config, now, manual):
        if member := config.get("operation"):
            return self.budget.eligible(member, now, manual) - now
        return self.holds.wait(scope(config), now, manual)

    def oldest(self, now):
        for key, entry in sorted(
            self.entries.items(), key=lambda pair: (pair[1].due, pair[0])
        ):
            if not isinstance(entry, Entry) or entry.due > now:
                continue
            if isinstance(entry, WeatherEntry):
                if not entry.candidate(now, self.epoch()):
                    if entry.tried and not (self.active and self.active.key == key):
                        entry.next_leg(now, self.epoch())
                    continue
            elif self.limit(entry.saved.config, now, False) > 0:
                continue
            return entry
        return None

    def reserve(self, saved, config, approved, token, epoch):
        now = time.monotonic()
        if (wait := self.limit(config, now, True)) > 0:
            return dict(reason="limit", wait=ceil(wait))
        if (self.active and self.active.receipt) or (
            self.last_manual and self.oldest(now)
        ):
            raise Fault("saved_busy")
        if self.active:
            self.test["wait_end"] = min(now + 11, self.active.deadline + 1)
            self.waiting = config, approved, token
        else:
            self.start_turn(None, saved, config, approved, token, epoch)

    def next_turn(self, now):
        if self.active and not self.waiting:
            return
        entry = self.oldest(now)
        if self.waiting:
            config, approved, token = self.waiting
            wait = self.limit(config, now, True)
            if now >= self.test["wait_end"] or wait > 0 or (entry and self.last_manual):
                self.refuse(wait)
            elif not self.active:
                self.waiting = None
                try:
                    self.start_turn(
                        None,
                        self.test["saved"],
                        config,
                        approved,
                        token,
                        self.test["epoch"],
                    )
                except Fault as error:
                    self.refuse(reason=str(error))
                except DB_ERRORS:
                    self.refuse(reason="offline")
                return
        if self.active or not entry or len(self.jobs.keys() - {""}) >= 2:
            return
        saved = entry.saved
        config = saved.config
        epoch = self.epoch()
        try:
            if isinstance(entry, WeatherEntry):
                member = entry.candidate(now, epoch)
                config = config | dict(operation=member)
                token = saved.secret() if member == weather.PIRATE else b""
            else:
                token = saved.secret()
            self.start_turn(entry, saved, config, saved.approved, token, epoch)
        except DB_ERRORS:
            return
        except Fault as error:
            if str(error) not in ("sleep", "conflict"):
                entry.complete(dict(reason=str(error)), now, time.time())
                self.freeze(entry)

    def refuse(self, wait=0, *, reason="saved_busy"):
        self.waiting = None
        self.test.update(
            result=dict(reason="limit", wait=ceil(wait)) if wait > 0 else reason,
            expires=time.monotonic() + 30,
        )

    def start_turn(self, entry, saved, config, approved, token, epoch):
        member = config.get("operation")
        stored = token is None or bool(entry and token)
        if token is None:
            token = saved.secret()
            if config.get("kind") in data.KINDS:
                data.headers(config, token)
        with self.authority(saved, epoch):
            now = time.monotonic()
            if not entry and (
                self.test["expires"] <= now
                or now >= self.test.get("wait_end", float("inf"))
            ):
                raise Fault("expired")
            if isinstance(entry, Observation):
                config = entry.request(now, time.time())
            if member:
                if entry:
                    entry.record_leg(member, epoch)
                self.budget.charge(member, now)
            elif not entry and config.get("kind") in data.KINDS:
                self.holds.start(scope(config), now)
            if entry:
                entry.started = now
                entry.attempted = time.time()
            job = Attempt(
                saved, config, approved, token, epoch, self.epoch, periodic=True
            )
            job.key = saved.instance if entry else ""
            job.stored = stored
            if not entry:
                self.test["stored"] = stored
            job.member = member
            job.scope = None if member else scope(config)
            self.active = job
            self.last_manual = not entry
        job.start()

    def supervise(self):
        job = self.active
        if not job or job.receipt:
            return
        done = job.advance()
        self.apply_hold(job)
        if not done:
            return
        if not job.receipt:
            job.receipt = time.monotonic(), time.time()

    def apply_hold(self, job):
        if job.hold_until:
            if job.member:
                self.budget.hold(job.member, job.hold_until)
            else:
                self.holds.hold(job.scope, job.hold_until)
            job.hold_until = 0

    def settle(self):
        job = self.active
        if not job or not job.receipt:
            return
        entry = self.entries.get(job.key)
        if job.valid():
            if time.monotonic() < job.retry_at:
                return
            try:
                if job.stored:
                    job.saved.secret()
                with self.authority(job.saved, job.epoch):
                    if job.key and entry and entry.saved == job.saved:
                        entry.complete(job.result, *job.receipt)
                        self.freeze(entry)
                    elif not job.key and self.test:
                        self.publish("", job)
            except DB_ERRORS:
                if job.key:
                    job.retry_at = time.monotonic() + 1
                    self.withdraw(job.key)
                    if self.waiting:
                        self.refuse()
                    return
                if self.test:
                    self.refuse(reason="offline")
            except Fault as error:
                if (
                    job.key
                    and entry
                    and entry.saved == job.saved
                    and str(error) == "credential"
                ):
                    entry.complete(dict(reason="credential"), *job.receipt)
                    self.withdraw(job.key)
                job.cancel.set()
        if not job.key and not job.valid():
            self.cancel_test()
        self.active = None

    def age(self, now):
        for entry in self.entries.values():
            if not isinstance(entry, Entry):
                continue
            if isinstance(entry, Observation):
                entry.expire(now, time.time())
            elif (
                entry.observed is not None
                and now - entry.observed >= 3 * entry.interval
            ):
                entry.discard()
            if (
                self.active
                and self.active.key == entry.saved.instance
                and self.active.receipt
            ):
                continue
            if entry.observed is not None:
                try:
                    if (
                        not isinstance(entry, WeatherEntry)
                        or entry.weather["supplier"] == weather.PIRATE
                    ):
                        entry.saved.secret()
                except Fault:
                    entry.complete(dict(reason="credential"), now, time.time())
            self.freeze(entry)

    def freeze(self, entry):
        now, utc = time.monotonic(), time.time()
        saved = entry.saved
        status = entry.snapshot(now, utc)
        if not isinstance(entry, WeatherEntry) and status["next"] is not None:
            wait = self.limit(saved.config, now, False)
            if wait > 0:
                status.update(next=max(status["next"], utc + wait), reason="limit")
        payload = json.dumps(status, ensure_ascii=False, separators=(",", ":")).encode()
        published = Published(
            saved.revision, now, getattr(entry, "age_utc", utc), payload
        )
        with self.observations:
            self.publications[saved.instance] = published

    def withdraw(self, key):
        with self.observations:
            self.publications.pop(key, None)

    def batch(self, db, keys):
        now, utc = time.monotonic(), time.time()
        packets = {}
        for key in dict.fromkeys(keys):
            if not key:
                continue
            instance, revision = key[:64], key[64:]
            item = self.publications.get(instance)
            if not item or item.revision != revision:
                continue
            try:
                saved = current(db, instance, revision)[2]
                saved.authorize(self.grants)
                if not saved.enabled:
                    continue
                packet = item.project(saved, now, utc)
                if (
                    "providers" not in saved.config
                    or (packet.get("weather") or {}).get("supplier") == weather.PIRATE
                ):
                    saved.secret()
                packets[key] = packet
            except Fault:
                continue
        return packets

    def local(self, instance, revision):
        if self.stop_event.is_set():
            return None
        key = instance + revision
        try:
            with self.database.transaction(nowait=True) as db, self.observations:
                return self.batch(db, [key]).get(key)
        except DB_ERRORS:
            return None

    def preview_batch(self, client, bindings):
        keys = json.loads(bindings)
        if (
            not isinstance(keys, list)
            or not 1 <= len(keys) <= 4
            or any(not isinstance(key, str) or len(key) != 96 for key in keys)
            or len(set(keys)) != len(keys)
        ):
            raise Fault("configuration")
        with (
            self.database.transaction(write=True, nowait=True) as db,
            self.observations,
        ):
            packets = self.batch(db, keys)
        end = time.monotonic() + 0.2
        for key in keys:
            value = packets.get(key, dict(error="pending"))
            part = json.dumps(
                {key: value}, ensure_ascii=False, separators=(",", ":")
            ).encode()
            if len(part) > ipc.LIMIT:
                part = json.dumps({key: dict(reason="size")}).encode()
            client.settimeout(max(0, end - time.monotonic()))
            client.sendall(part)
