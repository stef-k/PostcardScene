import threading
import time

import pytest
from test_canvas_video_browser import browser as browser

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


def test_disposable_read_during_photo_playback(catalog, browser, monkeypatch):
    from test_static_canvas import action, evaluate, machine_at, repeated_pair

    from postcardscene.connections.cache import Placement
    from postcardscene.runtime import connections
    from postcardscene.runtime.presentation import Outcome

    controller, surfaces, _ = browser
    db, policy = repeated_pair(catalog)
    state = machine_at(db, policy, surfaces, [0.0])
    assert action(state, "next") == Outcome.OK
    before = state.remaining, state.planner.history, state.static.exposure.starts.copy()
    saved = records.prepare(None, "Issues", True, CONFIG, b"")
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
    owner = Connections(db, threading.Event())
    owner.grants = {}
    owner.scan(0)
    entry = owner.entries[saved.instance]
    generation = (state.current, 1)
    layer = Placement(saved, generation)
    evaluate(
        controller,
        "window.photo=document.images[0]; window.issue=document.body.appendChild(document.createElement('output')); true",
    )

    def show(value):
        number = value[1] if value else None
        evaluate(controller, f"issue.textContent='{number or ''}'; true")

    start = time.monotonic()
    for seconds, result, expected in [
        (0, dict(reason="ok", iid=42), "42"),
        (900, dict(reason="timeout"), "42"),
        (2700, None, ""),
        (2701, dict(reason="ok", iid=43), "43"),
    ]:
        if result:
            entry.complete(result, start + seconds, 0)
        with monkeypatch.context() as patch:
            patch.setattr(connections.time, "monotonic", lambda: start + seconds)
            seen = []
            layer.tick(owner, lambda: (state.current, 1), seen.append)
        for value in seen:
            show(value)
        assert evaluate(controller, "issue.textContent") == expected
        assert evaluate(controller, "photo===document.images[0] && photo.complete")
    assert before == (
        state.remaining,
        state.planner.history,
        state.static.exposure.starts,
    )
