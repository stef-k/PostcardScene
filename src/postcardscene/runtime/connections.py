"""Runtime-owned polling, draft tests and local-only delivery."""

import json
import logging
import secrets
import threading
import time
from contextlib import nullcontext

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from postcardscene.connections import files, ipc
from postcardscene.connections.attempt import Attempt
from postcardscene.connections.cache import Entry
from postcardscene.connections.records import (
    Binding,
    Fault,
    current,
    snapshot,
    validate,
    validate_token,
)
from postcardscene.domain import Source
from postcardscene.persistence import DatabaseError
from postcardscene.runtime.private_listener import PrivateListener

DB_ERRORS = (DatabaseError, SQLAlchemyError)


class Connections(PrivateListener):
    def __init__(self, database, stop, schedule=None, owner=None):
        path = owner.path.with_name("connections.sock") if owner else ipc.PATH
        super().__init__(stop, path, name="connection-control", directory_owner=owner)
        self.database = database
        self.schedule = schedule
        self.lock = threading.Lock()
        self.entries = {}
        self.jobs = {}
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
            client.sendall(json.dumps(reply).encode())
        except (KeyError, OSError):
            return

    def saved(self, fields):
        with self.database.transaction(nowait=True) as db:
            return current(db, fields["instance"], fields["revision"])[2]

    def command(self, op, fields, token):
        if op in ("poll", "cancel"):
            return self.poll(op, fields)
        saved = self.saved(fields) if fields["instance"] else None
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
            entry.retry(time.monotonic())
        return dict(reason="queued")

    def read(self, saved):
        if not saved:
            raise Fault("conflict")
        if not saved.enabled:
            raise Fault("disabled")
        entry = self.entries.get(saved.instance)
        if not entry or entry.saved != saved:
            raise Fault("pending")
        try:
            saved.secret()
        except Fault:
            entry.discard()
            raise
        with self.database.transaction(nowait=True) as db:
            if current(db, saved.instance, saved.revision)[2] != saved:
                raise Fault("conflict")
            return entry.snapshot(time.monotonic(), time.time()) | dict(
                asleep=self.epoch() is None, running=saved.instance in self.jobs
            )

    def local(self, instance, revision):
        """One local snapshot for the current trusted placement. Fail closed on contention."""
        if self.stop_event.is_set() or not self.lock.acquire(False):
            return None
        try:
            saved = self.saved(dict(instance=instance, revision=revision))
            saved.authorize(self.grants)
            if self.stop_event.is_set():
                return None
            return self.read(saved)
        except (Fault, DatabaseError, SQLAlchemyError):
            return None
        finally:
            self.lock.release()

    def begin(self, saved, fields, token, epoch):
        if self.test or "" in self.jobs:
            raise Fault("busy")
        config = fields["config"]
        approved = validate(config, self.grants)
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
        self.jobs[""] = Attempt(saved, config, approved, token, epoch, self.epoch)
        return dict(handle=handle)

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
            reason = self.test["result"]
            self.test = None
            return dict(reason=reason)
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
                    if now >= next_scan:
                        next_scan = now + 1
                        self.scan(now)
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
                rows = {
                    s.instance: snapshot(s, b)
                    for s, b in db.execute(
                        select(Source, Binding)
                        .join(Binding)
                        .where(Source.kind == "project_issues")
                        .limit(32)
                    )
                }
        except DB_ERRORS:
            return
        for job in self.jobs.values():
            if job.saved and rows.get(job.saved.instance) != job.saved:
                job.cancel.set()
        entries = {}
        for key, saved in rows.items():
            if not saved.enabled or saved.review:
                continue
            entry = self.entries.get(key)
            if not entry or entry.saved != saved:
                entry = Entry(saved, now)
            if (
                entry.observed is not None
                and now - entry.observed >= 3 * entry.interval
            ):
                entry.discard()
            entries[key] = entry
        self.entries = entries
        if self.test and self.test["saved"]:
            target = self.test["saved"]
            if rows.get(target.instance) != target:
                self.cancel_test()

    def dispatch(self, now):
        for key, entry in sorted(
            self.entries.items(), key=lambda item: (item[1].due, item[0])
        ):
            if len(self.jobs.keys() - {""}) >= 2 or entry.due > now:
                return
            if key in self.jobs:
                continue
            saved = entry.saved
            try:
                saved.authorize(self.grants)
                token = saved.secret()
                if self.saved(vars(saved)) != saved:
                    continue
            except Fault as error:
                entry.complete(dict(reason=str(error)), now, time.time())
                continue
            except DB_ERRORS:
                continue
            epoch = self.epoch()
            if epoch is None:
                return
            entry.started = now
            entry.attempted = time.time()
            self.jobs[key] = Attempt(
                saved, saved.config, saved.approved, token, epoch, self.epoch
            )

    def collect(self):
        for key, job in list(self.jobs.items()):
            if job.thread.is_alive():
                continue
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
            del self.jobs[key]

    def publish(self, key, job):
        now = time.monotonic()
        result = job.result if now < job.deadline else dict(reason="timeout")
        if key:
            entry = self.entries.get(key)
            if entry and entry.saved == job.saved:
                entry.complete(result, now, time.time())
        elif self.test:
            reason = result["reason"]
            self.test["result"] = (
                "empty" if reason == "ok" and result["iid"] is None else reason
            )
            self.test["expires"] = now + 30
