import threading
import time

import pytest

from postcardscene.connections import records
from postcardscene.connections.cache import Entry
from postcardscene.persistence import Database
from postcardscene.runtime.connections import Connections
from postcardscene.schema import upgrade_database

CONFIG = dict(
    version=1,
    auth="anonymous",
    network="public",
    origin="https://127.0.0.1:443",
    project=7,
    minutes=15,
)


def test_outage_and_recovery():
    saved = records.prepare(None, "Issues", True, CONFIG, b"")
    entry = Entry(saved, 0)
    entry.complete(dict(reason="ok", iid=42), 0, 100)
    assert entry.snapshot(899, 0)["state"] == "fresh"
    for minute, due in ((15, 16), (16, 18), (18, 22)):
        entry.complete(dict(reason="timeout"), minute * 60, 100)
        assert entry.due == due * 60
        assert entry.snapshot(minute * 60, 0)["state"] == "stale"
    assert entry.snapshot(2699, 0)["iid"] == 42
    assert entry.snapshot(2700, 0)["state"] == "unavailable"
    entry.complete(dict(reason="ok", iid=None), 2800, 0)
    assert entry.snapshot(2800, 0)["state"] == "fresh"
    entry.complete(dict(reason="ok", iid=43), 2900, 0)
    entry.complete(dict(reason="limit", delay=600), 3000, 0)
    entry.started = 3000
    with pytest.raises(records.Fault, match="wait"):
        entry.retry(3100)
    entry.complete(dict(reason="auth"), 3600, 0)
    assert entry.snapshot(3600, 0)["iid"] is None


def test_unscheduled_worker_rejects_local_and_retires(tmp_path):
    db = Database(tmp_path / "db")
    upgrade_database(db.path)
    saved = records.prepare(None, "Issues", True, CONFIG, b"")
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
    stop = threading.Event()
    owner = Connections(db, stop)
    owner.path = tmp_path / "connections.sock"
    owner.start()
    try:
        until = time.monotonic() + 5
        while time.monotonic() < until:
            status = owner.local(saved.instance, saved.revision)
            if status and status["reason"] == "destination":
                break
            time.sleep(0.05)
        else:
            pytest.fail(str(status))
        changed = records.prepare(saved, "Renamed", True, CONFIG, b"")
        with db.transaction(write=True) as session:
            records.save(session, saved, changed)
        assert owner.local(saved.instance, saved.revision) is None
    finally:
        stop.set()
        owner.join()
    assert not owner.path.exists()
