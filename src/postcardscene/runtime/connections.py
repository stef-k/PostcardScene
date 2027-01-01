"""Runtime-owned polling, draft tests and local-only delivery."""

import json
import logging
import secrets
import threading
import time
from contextlib import nullcontext
from dataclasses import replace
from math import ceil

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from postcardscene.connections import data as external
from postcardscene.connections import files, ipc, weather
from postcardscene.connections.attempt import Attempt
from postcardscene.connections.cache import Entry
from postcardscene.connections.observations import Holds, Observation
from postcardscene.connections.records import (
    Binding,
    Fault,
    current,
    snapshot,
    validate,
    validate_token,
)
from postcardscene.connections.rounds import Budget, WeatherEntry
from postcardscene.domain import Source
from postcardscene.immich import activation
from postcardscene.immich.admission import observe, publish_observations
from postcardscene.immich.index import Pages
from postcardscene.immich.schedule import Schedule, finish_turn, graph
from postcardscene.persistence import DatabaseError
from postcardscene.runtime.private_listener import PrivateListener

DB_ERRORS = (DatabaseError, SQLAlchemyError)


class Connections(PrivateListener):
    def __init__(self, database, stop, schedule=None, owner=None, *, policy=None):
        path = owner.path.with_name("connections.sock") if owner else ipc.PATH
        super().__init__(stop, path, name="connection-control", directory_owner=owner)
        self.database = database
        self.policy = policy
        self.schedule = schedule
        self.lock = threading.Lock()
        self.budget = Budget()
        self.holds = Holds()
        self.pages = Pages()
        self.embargoes = {}
        self.review = None
        self.widgets = {}
        self.entries = {}
        self.jobs = {}
        self.browse = None
        self.test = None
        self.poller = threading.Thread(target=self.run, name="connections", daemon=True)

    def start(self):
        self.grants = files.available()
        try:
            super().start()
        except FileNotFoundError:
            # Catalog-only development hosts may lack the managed directory.
            pass
        except (OSError, ValueError, TypeError):
            logging.getLogger(__name__).warning(
                "Connection control unavailable. Check runtime directory."
            )
        self.poller.start()

    def join(self):
        self.poller.join(2)
        self.stop()
        if self.poller.is_alive():
            raise RuntimeError("Connection shutdown failed.")

    def epoch(self):
        if self.stop_event.is_set():
            return None
        return self.schedule.connection_epoch if self.schedule else 0

    def _serve(self, client):
        try:
            client.settimeout(0.2)
            if not self._authorized(client) or not ipc.peer(
                client, "postcardscene-web"
            ):
                return
            try:
                op, fields, token = ipc.unpack(client.recv(ipc.LIMIT + 1))
                with self.lock:
                    reply = self.command(op, fields, token)
            except Fault as error:
                reply = dict(error=str(error))
            except DB_ERRORS:
                reply = dict(error="offline")
            except (TypeError, KeyError, ValueError, RecursionError):
                reply = dict(error="configuration")
            data = json.dumps(reply, ensure_ascii=False).encode()
            client.sendall(
                data if len(data) <= ipc.LIMIT else b'{"error":"configuration"}'
            )
        except (KeyError, OSError):
            return

    def saved(self, fields):
        with self.database.transaction(nowait=True) as db:
            return current(db, fields["instance"], fields["revision"])[2]

    def command(self, op, fields, token):
        if op in ("poll", "chunk") and self.schedule and self.epoch() is None:
            self.cancel_test()
            raise Fault("sleep")
        if op == "chunk":
            from postcardscene.immich.samples import chunk

            return chunk(self, fields)
        if op == "show":
            return activation.command(self, fields)
        if op in ("poll", "cancel"):
            return self.poll(op, fields)
        saved = self.saved(fields) if fields["instance"] else None
        if op == "preview":
            from postcardscene.immich.preview import begin

            return begin(self, saved, fields)
        if op == "browse":
            from postcardscene.immich.discovery import begin

            epoch = self.epoch()
            if epoch is None:
                raise Fault("sleep")
            return begin(self, saved, fields, epoch)
        if op == "immich":
            from postcardscene.immich.enrollment import begin

            epoch = self.epoch()
            if epoch is None:
                raise Fault("sleep")
            return begin(self, saved, fields, token, epoch)
        if op == "test" and saved and saved.config.get("kind") == "immich":
            raise Fault("configuration")
        if saved:
            saved.authorize(self.grants)
        if op == "status":
            return self.read(saved)
        epoch = self.epoch()
        if epoch is None:
            raise Fault("sleep")
        if op == "test":
            return self.begin(saved, fields, token, epoch)
        if not saved or not saved.enabled:
            raise Fault("disabled")
        entry = self.entries.get(saved.instance)
        if not entry or entry.saved != saved:
            raise Fault("pending")
        if saved.instance not in self.jobs:
            if isinstance(entry, Observation) and self.holds.wait(
                saved.config["origin"], time.monotonic()
            ):
                raise Fault("wait")
            entry.retry(time.monotonic())
        return dict(reason="queued")

    def read(self, saved, *, session=None):
        if not saved:
            raise Fault("conflict")
        if not saved.enabled:
            raise Fault("disabled")
        entry = self.entries.get(saved.instance)
        if not entry or entry.saved != saved:
            raise Fault("pending")
        try:
            if "providers" not in saved.config or (
                getattr(entry, "weather", None)
                and entry.weather["supplier"] == weather.PIRATE
            ):
                saved.secret()
        except Fault:
            entry.discard()
            if isinstance(entry, WeatherEntry):
                entry.complete(dict(reason="credential"), time.monotonic(), time.time())
            raise
        with (
            nullcontext(session)
            if session is not None
            else self.database.transaction(nowait=True)
        ) as db:
            if current(db, saved.instance, saved.revision)[2] != saved:
                raise Fault("conflict")
            if isinstance(entry, Schedule):
                return entry.status(time.monotonic())
            return entry.snapshot(time.monotonic(), time.time()) | dict(
                asleep=self.epoch() is None, running=saved.instance in self.jobs
            )

    def local(self, instance, revision, *, session=None):
        """One local snapshot for the current trusted placement. Fail closed on contention."""
        if not self.lock.acquire(False):
            if session is not None:
                raise BlockingIOError
            return None
        try:
            saved = (
                current(session, instance, revision)[2]
                if session is not None
                else self.saved(dict(instance=instance, revision=revision))
            )
            saved.authorize(self.grants)
            if self.stop_event.is_set():
                return None
            return self.read(saved, session=session)
        except Fault:
            return None
        except DB_ERRORS:
            if session is not None:
                raise BlockingIOError from None
            return None
        finally:
            self.lock.release()

    def begin(self, saved, fields, token, epoch):
        if self.test or "" in self.jobs:
            raise Fault("busy")
        config = dict(fields["config"])
        if config.get("kind") == "immich":
            raise Fault("configuration")
        member = config.pop("operation", None)
        if member:
            return self.weather_test(saved, fields, config, member, token, epoch)
        if "providers" in config or (saved and "providers" in saved.config):
            raise Fault("configuration")
        approved = validate(config, self.grants, testing=True)
        if config.get("kind") in external.KINDS:
            return self.data_test(saved, fields, config, approved, token, epoch)
        if token:
            validate_token(token)
            if config["auth"] != "token":
                raise Fault("token")
        elif config["auth"] == "token":
            if not saved or any(
                config[k] != saved.config[k]
                for k in ("project", "origin", "network", "auth")
            ):
                raise Fault("token")
            token = saved.secret()
        return self.start_test(saved, fields, config, approved, token, epoch)

    def data_test(self, saved, fields, c, approved, token, epoch):
        if saved and saved.config.get("kind") != c["kind"]:
            raise Fault("configuration")
        if c["auth"] == "token":
            if (
                not token
                and saved
                and saved.aad() == replace(saved, config=c, approved=approved).aad()
            ):
                token = saved.secret()
            validate_token(token)
            external.headers(c, token)
        elif token:
            raise Fault("clear")
        wait = self.holds.wait(c["origin"], time.monotonic(), True)
        if wait:
            return dict(reason="limit", wait=ceil(wait))
        return self.start_test(
            saved, fields, c | dict(inspect=True), approved, token, epoch
        )

    def weather_test(self, saved, fields, c, member, token, epoch):
        if saved and "providers" not in saved.config:
            raise Fault("configuration")
        if member == weather.SEARCH:
            weather.query(c["query"])
            if set(c) != {"query"}:
                raise Fault("configuration")
        else:
            validate(c, {})
            if member not in c["providers"]:
                raise Fault("configuration")
        if member == weather.PIRATE:
            if not token and saved and saved.aad() == replace(saved, config=c).aad():
                token = saved.secret()
            validate_token(token)
            if self.budget.busy:
                raise Fault("busy")
        elif token:
            raise Fault("token")
        now = time.monotonic()
        wait = self.budget.eligible(member, now, True) - now
        if wait > 0:
            return dict(reason="limit", wait=ceil(wait))
        c["operation"] = member
        return self.start_test(saved, fields, c, [], token, epoch)

    def start_test(self, saved, fields, config, approved, token, epoch):
        if saved and self.saved(fields) != saved:
            raise Fault("conflict")
        handle = secrets.token_hex(16)
        self.test = dict(
            handle=handle,
            owner=fields["owner"],
            epoch=epoch,
            expires=time.monotonic() + 3,
            result=None,
            saved=saved,
        )
        self.launch("", saved, config, approved, token, epoch)
        return dict(handle=handle)

    def launch(self, key, saved, config, approved, token, epoch):
        member = config.get("operation")
        if member:
            self.budget.charge(member, time.monotonic())
        job = Attempt(saved, config, approved, token, epoch, self.epoch)
        if config.get("kind") in external.KINDS:
            job.origin = config["origin"]
            self.holds.start(job.origin, time.monotonic(), not key)
        job.member = member
        self.jobs[key] = job

    def cancel_test(self):
        if "" in self.jobs:
            self.jobs[""].cancel.set()
        self.test = None

    def poll(self, op, fields):
        if not self.test or any(self.test[k] != v for k, v in fields.items()):
            raise Fault("expired")
        saved = self.test["saved"]
        if saved:
            try:
                if self.saved(vars(saved)) != saved:
                    raise Fault("conflict")
            except Fault:
                self.cancel_test()
                raise
        if (
            op == "cancel"
            or self.test["epoch"] != self.epoch()
            or self.test["expires"] <= time.monotonic()
        ):
            self.cancel_test()
            raise Fault("expired")
        if self.test["result"]:
            if "sample" in self.test:
                from postcardscene.immich.samples import first

                if "offset" in self.test:
                    raise Fault("expired")
                return first(self)
            if "discovery" in self.test:
                from postcardscene.immich.discovery import complete

                test, self.test = self.test, None
                return complete(self, test)
            if "enroll" in self.test:
                from postcardscene.immich.enrollment import consume

                test, self.test = self.test, None
                return consume(self, test)
            reason = self.test["result"]
            self.test = None
            return reason if isinstance(reason, dict) else dict(reason=reason)
        self.test["expires"] = time.monotonic() + 3
        return dict(reason="testing")

    def run(self):
        next_scan = 0
        try:
            while not self.stop_event.is_set():
                with self.lock:
                    now = time.monotonic()
                    if self.test and (
                        self.test["expires"] <= now
                        or self.test["epoch"] != self.epoch()
                    ):
                        self.cancel_test()
                    if self.browse and (
                        self.browse.expires <= now or self.browse.epoch != self.epoch()
                    ):
                        self.browse = None
                    if now >= next_scan:
                        next_scan = now + 1
                        self.scan(now)
                    if self.epoch() is None:
                        for job in self.jobs.values():
                            job.cancel.set()
                        for key, entry in list(self.entries.items()):
                            if isinstance(entry, Schedule):
                                entry.discard()
                                del self.entries[key]
                    activation.maintain(self)
                    self.collect()
                    if self.epoch() is not None:
                        self.dispatch(now)
                self.stop_event.wait(0.05)
        except Exception:
            self.failure = "refresh_failed"
            self.stop_event.set()
        finally:
            for job in self.jobs.values():
                job.cancel.set()
            end = time.monotonic() + 1.1
            for job in self.jobs.values():
                job.thread.join(max(0, end - time.monotonic()))
                if job.thread.is_alive() or job.failed:
                    self.failure = "cleanup_failed"

    def scan(self, now):
        try:
            with self.database.transaction(nowait=True) as db:
                rows = {}
                for s, b in db.execute(
                    select(Source, Binding)
                    .join(Binding)
                    .where(
                        Source.kind.in_(
                            ("project_issues", "weather", "immich", *external.KINDS)
                        )
                    )
                    .limit(32)
                ):
                    try:
                        rows[s.instance] = snapshot(s, b)
                    except Fault:
                        continue
                try:
                    widgets = (
                        graph(db)
                        if any(s.config.get("kind") == "immich" for s in rows.values())
                        else {}
                    )
                except ValueError:
                    widgets = {}
        except DB_ERRORS:
            return
        self.embargoes = {
            k: v for k, v in self.embargoes.items() if k in rows and v > now
        }
        self.widgets = widgets
        for job in self.jobs.values():
            if job.saved and rows.get(job.saved.instance) != job.saved:
                job.cancel.set()
        entries = {}
        for key, saved in rows.items():
            if not saved.enabled or saved.review:
                continue
            if saved.config.get("kind") == "immich":
                items = tuple(
                    dict.fromkeys(i for i in widgets.values() if i.instance == key)
                )
                if items and self.epoch() is not None:
                    old = self.entries.get(key)
                    if (
                        isinstance(old, Schedule)
                        and old.saved == saved
                        and old.items == items
                    ):
                        entries[key] = old
                        old.membership.expire(now)
                    else:
                        entries[key] = Schedule(saved, items, self.pages, now)
                continue
            entry = self.entries.get(key)
            if not entry or entry.saved != saved:
                try:
                    saved.authorize(self.grants)
                except Fault:
                    continue
                entry = (
                    WeatherEntry(saved, now, budget=self.budget)
                    if "providers" in saved.config
                    else Observation(saved, now)
                    if saved.config.get("kind") in external.KINDS
                    else Entry(saved, now)
                )
            if (
                entry.observed is not None
                and now - entry.observed >= 3 * entry.interval
            ):
                entry.discard()
            entries[key] = entry
        for key, prior in self.entries.items():
            if isinstance(prior, Schedule) and entries.get(key) is not prior:
                prior.discard()
                if key in self.jobs:
                    self.jobs[key].cancel.set()
        self.entries = entries
        if self.test and self.test["saved"]:
            target = self.test["saved"]
            if rows.get(target.instance) != target:
                self.cancel_test()

    def dispatch(self, now):
        entries = dict(self.entries)
        if self.review and self.review.alive() and self.review.state == "checking":
            entries.update(
                {
                    "@" + k: v
                    for k, v in self.review.entries.items()
                    if not v.failures_present()
                }
            )
        for key, entry in sorted(
            entries.items(), key=lambda item: (item[1].due, item[0])
        ):
            if len(self.jobs.keys() - {""}) >= 2 or entry.due > now:
                return
            instance = key.removeprefix("@")
            if (
                instance in self.jobs
                or "@" + instance in self.jobs
                or self.embargoes.get(instance, 0) > now
            ):
                continue
            peer = entries.get(instance if key.startswith("@") else "@" + instance)
            self.dispatch_one(key, entry, now, peer)

    def dispatch_one(self, key, entry, now, peer):
        saved = entry.saved
        epoch = self.epoch()
        if epoch is None:
            return
        config = saved.config
        approved = saved.approved
        try:
            saved.authorize(self.grants)
            if self.saved(vars(saved)) != saved:
                return
            if isinstance(entry, Observation):
                if self.holds.wait(config["origin"], now):
                    return
                token = saved.secret()
                config = entry.request(now, time.time())
            elif isinstance(entry, Schedule):
                token = saved.secret()
                config = entry.turn(now)
                if config is None:
                    return
            elif isinstance(entry, WeatherEntry):
                member = entry.next_leg(now, epoch)
                if not member:
                    return
                config = config | dict(operation=member)
                approved = []
                token = saved.secret() if member == weather.PIRATE else b""
            else:
                token = saved.secret()
        except Fault as error:
            self.finish(key, entry, dict(reason=str(error)), now, time.time())
            return
        except DB_ERRORS:
            return
        if epoch != self.epoch():
            return
        entry.started = now
        entry.attempted = time.time()
        self.launch(key, saved, config, approved, token, epoch)
        if isinstance(entry, Schedule):
            self.jobs[key].schedule = entry
        if isinstance(peer, Schedule) and peer.saved == saved and peer.due <= now:
            if reservation := peer.join(config, now):
                self.jobs[key].joined = (peer, reservation)

    def collect(self):
        for key, job in list(self.jobs.items()):
            running = job.thread.is_alive()
            if (
                not key
                and self.test
                and getattr(job, "losses", None)
                and not job.cancel.is_set()
                and self.epoch() == job.epoch
            ):
                while job.losses:
                    observe(self, job.saved, *job.losses.popleft(), started=job.started)
            if running:
                continue
            if job.receipt is None:
                job.receipt = time.monotonic(), time.time()
            if getattr(job, "member", None):
                self.budget.finish(job.member, job.result, job.receipt[0])
                job.member = None
            if getattr(job, "origin", None):
                self.holds.finish(
                    job.origin, job.receipt[0], job.result.get("delay", 0)
                )
                job.origin = None
            if job.failed:
                raise RuntimeError("Worker retirement failed.")
            try:
                with self.database.transaction(write=True, nowait=True) as db:
                    s = job.saved
                    if s and current(db, s.instance, s.revision)[2] != s:
                        job.cancel.set()
                    admission = (
                        self.schedule.connection_admission()
                        if self.schedule
                        else nullcontext(0)
                    )
                    # Local setup reads schedule readiness under the mailbox.
                    with (
                        getattr(self.stop_event, "mailbox", nullcontext()),
                        admission as epoch,
                    ):
                        if (
                            not job.cancel.is_set()
                            and epoch == job.epoch
                            and not self.stop_event.is_set()
                        ):
                            self.publish(key, job)
            except DB_ERRORS:
                continue
            except Fault:
                job.cancel.set()
            if not key and not job.valid():
                self.cancel_test()
            self.pages.free += getattr(job, "reserved", 0)
            del self.jobs[key]

    def schedules(self, instance, saved):
        entries = [(instance, self.entries.get(instance))]
        if self.review:
            entries.append(("@" + instance, self.review.entries.get(instance)))
        for key, entry in entries:
            if isinstance(entry, Schedule) and entry.saved == saved:
                yield key, entry

    def finish(self, key, entry, result, now, utc):
        if not isinstance(entry, Schedule):
            entry.complete(result, now, utc)
            return
        finish_turn(self, key, entry, result, now, utc)

    def publish(self, key, job):
        result = job.result
        if key:
            entry = self.entries.get(key)
            # collect already holds schedule admission and checked the job epoch.
            if key.startswith("@") and self.review and self.review.accepts(job.epoch):
                entry = self.review.entries.get(key[1:])
            if (
                entry
                and entry.saved == job.saved
                and getattr(job, "schedule", entry) is entry
            ):
                if joined := getattr(job, "joined", None):
                    peer, reservation = joined
                    if any(
                        other is peer
                        for _, other in self.schedules(job.saved.instance, job.saved)
                    ) and peer.consume(reservation, entry.started):
                        self.finish(
                            ("@" if not key.startswith("@") else "")
                            + job.saved.instance,
                            peer,
                            result,
                            *job.receipt,
                        )
                self.finish(key, entry, result, *job.receipt)
        elif self.test:
            now = time.monotonic()
            reason = result["reason"]
            if "sample" in self.test or "discovery" in self.test:
                publish_observations(self, job)
            if (
                "sample" in self.test
                or "discovery" in self.test
                or "enroll" in self.test
                or "weather" in result
                or "choices" in result
                or "content" in result
            ):
                self.test["result"] = result
                self.test["expires"] = now + 30
                return
            self.test["result"] = (
                "empty" if reason == "ok" and result["iid"] is None else reason
            )
            self.test["expires"] = now + 30
