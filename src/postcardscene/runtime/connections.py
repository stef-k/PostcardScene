"""Runtime-owned polling, draft tests and local-only delivery."""

import json
import logging
import secrets
import threading
import time
from concurrent.futures import Future
from contextlib import nullcontext
from queue import Empty, Full, Queue

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from postcardscene.connections import data as external
from postcardscene.connections import files, ipc
from postcardscene.connections.attempt import Attempt
from postcardscene.connections.cache import Entry
from postcardscene.connections.observations import Holds, Observation
from postcardscene.connections.records import (
    Binding,
    Fault,
    current,
    snapshot,
)
from postcardscene.connections.rounds import Budget, WeatherEntry
from postcardscene.domain import CONNECTION_KINDS, Source
from postcardscene.immich import activation
from postcardscene.immich.admission import observe, publish_observations
from postcardscene.immich.index import Pages
from postcardscene.immich.schedule import Schedule, finish_turn, graph
from postcardscene.persistence import DatabaseError
from postcardscene.runtime.private_listener import PrivateListener

from .connection_tests import TestAdmission
from .periodic import Periodic

DB_ERRORS = (DatabaseError, SQLAlchemyError)


class Connections(Periodic, TestAdmission, PrivateListener):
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
        self.jobs = {}  # Immich only
        self.commands = Queue(maxsize=1)
        self.publications = {}
        self.observations = threading.Lock()
        self.family = None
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
        self.poller.join(3)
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
                if op == "observations":
                    self.preview_batch(client, fields["bindings"])
                    return
                if op in ("test", "retry"):
                    reply_future = Future()
                    self.commands.put_nowait((reply_future, op, fields, token))
                    try:
                        reply = reply_future.result(0.4)
                    except TimeoutError:
                        reply_future.cancel()
                        raise Fault("offline") from None
                else:
                    with self.lock:
                        reply = self.command(op, fields, token)
            except Fault as error:
                reply = dict(error=str(error))
            except (Full, *DB_ERRORS):
                reply = dict(error="offline")
            except (TypeError, KeyError, ValueError, RecursionError):
                reply = dict(error="configuration")
            data = json.dumps(reply, ensure_ascii=False, separators=(",", ":")).encode()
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
        if op in ("preview", "browse", "immich") and self.occupied("immich"):
            raise Fault("busy")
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
        if saved.instance not in self.jobs and (
            not self.active or self.active.key != saved.instance
        ):
            entry.retry(time.monotonic())
            if isinstance(entry, Entry):
                self.freeze(entry)
        return dict(reason="queued")

    def read(self, saved):
        if not saved or not saved.enabled:
            raise Fault("disabled")
        entry = self.entries.get(saved.instance)
        if isinstance(entry, Schedule) and entry.saved == saved:
            saved.secret()
            return entry.status(time.monotonic())
        packet = self.local(saved.instance, saved.revision)
        if packet is None:
            raise Fault("pending")
        return packet | dict(
            asleep=self.epoch() is None,
            running=bool(self.active and self.active.key == saved.instance),
        )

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
        if config.get("kind") == "immich":
            self.preference = None
            self.family = "immich"
            self.launch("", saved, config, approved, token, epoch)
        else:
            # A refused reservation never occupied the handle. Preserve the
            # original release time for the other family's one-second wait.
            try:
                reply = self.reserve(saved, config, approved, token, epoch)
            except (Fault, *DB_ERRORS):
                self.test = None
                raise
            if reply:
                self.test = None
                return reply
            self.family = "periodic"
            self.preference = None
            if self.waiting:
                return dict(handle=handle, reason="waiting")
        return dict(handle=handle)

    def launch(self, key, saved, config, approved, token, epoch):
        self.jobs[key] = Attempt(saved, config, approved, token, epoch, self.epoch)

    def cancel_test(self):
        if "" in self.jobs:
            self.jobs[""].cancel.set()
        if self.active and not self.active.key:
            self.active.cancel.set()
        self.release()

    def poll(self, op, fields):
        if not self.test or any(self.test[k] != v for k, v in fields.items()):
            raise Fault("expired")
        if (
            op == "cancel"
            or self.test["epoch"] != self.epoch()
            or self.test["expires"] <= time.monotonic()
        ):
            self.cancel_test()
            raise Fault("expired")
        saved = self.test["saved"]
        if saved:
            try:
                if self.saved(vars(saved)) != saved:
                    raise Fault("conflict")
                if self.test.get("stored"):
                    saved.secret()
            except Fault:
                self.cancel_test()
                raise
        if self.test["result"]:
            if "sample" in self.test:
                from postcardscene.immich.samples import first

                if "offset" in self.test:
                    raise Fault("expired")
                return first(self)
            if "discovery" in self.test:
                from postcardscene.immich.discovery import complete

                test = self.test
                self.release()
                return complete(self, test)
            if "enroll" in self.test:
                from postcardscene.immich.enrollment import consume

                test = self.test
                self.release()
                return consume(self, test)
            reason = self.test["result"]
            self.release()
            return reason if isinstance(reason, dict) else dict(reason=reason)
        self.test["expires"] = time.monotonic() + 3
        return dict(reason="waiting" if self.waiting else "testing")

    def take_command(self):
        try:
            future, op, fields, token = self.commands.get_nowait()
        except Empty:
            return
        if future.set_running_or_notify_cancel():
            try:
                future.set_result(self.command(op, fields, token))
            except Exception as error:
                future.set_exception(error)

    def expire_handles(self, now):
        if self.test and (
            self.test["expires"] <= now or self.test["epoch"] != self.epoch()
        ):
            self.cancel_test()
        if self.browse and (
            self.browse.expires <= now or self.browse.epoch != self.epoch()
        ):
            self.browse = None

    def run(self):
        next_scan = 0
        try:
            while not self.stop_event.is_set():
                self.supervise()
                if not self.lock.acquire(timeout=0.025):
                    continue
                try:
                    now = time.monotonic()
                    self.expire_handles(now)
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
                    self.settle()
                    self.take_command()
                    activation.maintain(self)
                    self.collect()
                    if self.epoch() is not None:
                        self.dispatch(now)
                finally:
                    self.lock.release()
                self.stop_event.wait(0.025)
        except Exception:
            self.failure = (
                "cleanup_failed"
                if self.active and self.active.failed
                else "refresh_failed"
            )
            self.stop_event.set()
        finally:
            for job in self.jobs.values():
                job.cancel.set()
            self.cancel_test()
            if self.active:
                try:
                    while not self.active.retire_periodic():
                        pass
                    self.apply_hold(self.active)
                except Exception:
                    self.failure = "cleanup_failed"
            end = time.monotonic() + 1.1
            for job in self.jobs.values():
                job.thread.join(max(0, end - time.monotonic()))
                if job.thread.is_alive() or job.failed:
                    self.failure = "cleanup_failed"

    def configuration(self):
        try:
            with self.database.transaction(nowait=True) as db:
                rows = {}
                for s, b in db.execute(
                    select(Source, Binding)
                    .join(Binding)
                    .where(Source.kind.in_(CONNECTION_KINDS))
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
            return None
        return rows, widgets

    def scan(self, now):
        self.age(now)
        config = self.configuration()
        if config is None:
            return
        rows, widgets = config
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
                self.freeze(entry)
            entries[key] = entry
        for key, prior in self.entries.items():
            if isinstance(prior, Schedule) and entries.get(key) is not prior:
                prior.discard()
                if key in self.jobs:
                    self.jobs[key].cancel.set()
        if (
            self.active
            and self.active.saved
            and rows.get(self.active.saved.instance) != self.active.saved
        ):
            self.active.cancel.set()
        for key in self.entries.keys() - entries.keys():
            self.withdraw(key)
        self.entries = entries
        if self.test and self.test["saved"]:
            target = self.test["saved"]
            if rows.get(target.instance) != target:
                self.cancel_test()

    def dispatch(self, now):
        self.next_turn(now)
        entries = {k: e for k, e in self.entries.items() if isinstance(e, Schedule)}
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
            if (
                len(self.jobs.keys() - {""}) + bool(self.active and self.active.key)
                >= 2
                or entry.due > now
            ):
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
            token = saved.secret()
            config = entry.turn(now)
            if config is None:
                return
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
