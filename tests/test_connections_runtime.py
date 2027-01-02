import threading
import time

import pytest
from test_canvas_video_browser import browser as browser

from postcardscene.connections import records
from postcardscene.connections import weather as w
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
    entry.retry(3100)
    assert entry.due == 3600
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
            owner.freeze(entry)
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


def test_completion_waiting_for_local_controls_rechecks_stop(catalog):
    from types import SimpleNamespace

    from postcardscene.runtime.local_setup import LocalSetup
    from postcardscene.runtime.playback import RuntimeStop
    from postcardscene.runtime.schedule import ScheduleWorker

    db = catalog[0]
    waiting = threading.Event()
    collector = None

    class Mailbox(threading.Condition):
        def __enter__(self):
            if threading.current_thread() is collector:
                waiting.set()
            return super().__enter__()

    stop = RuntimeStop()
    stop.mailbox = Mailbox()
    schedule = ScheduleWorker(db, None, stop)
    schedule._publish(state="ready", desired_active=True, applied_active=True)
    owner = Connections(db, stop, schedule)
    owner.grants = {}
    owner.command("test", dict(instance="", owner="test", config=CONFIG), b"")
    job = owner.active
    while not job.receipt:
        owner.supervise()
        time.sleep(0.01)
    assert job.result == {"reason": "destination"}
    draft = owner.test
    collector = threading.Thread(target=owner.settle, daemon=True)

    ready = SimpleNamespace(state="ready", operating_active=True)
    host = SimpleNamespace(
        stop_event=stop,
        schedule_worker=schedule,
        panel_coordinator=SimpleNamespace(status=ready),
        output_monitor=SimpleNamespace(
            status=SimpleNamespace(state="running", display=None), readiness=None
        ),
        controls=SimpleNamespace(),
        playback_worker=SimpleNamespace(),
    )
    local = LocalSetup(host, None)

    def refresh():
        with stop.mailbox:
            collector.start()
            assert waiting.wait(2)
            local.offer()
            stop.set()

    controls = threading.Thread(target=refresh, daemon=True)
    controls.start()
    controls.join(3)
    collector.join(3)
    assert not controls.is_alive() and not collector.is_alive()
    assert stop.is_set() and not owner.active
    assert draft["result"] is None and owner.test is None


@pytest.mark.parametrize("first", ["completion", "sleep", "cancel"])
def test_show_completion_with_schedule_and_sleep(catalog, monkeypatch, first):
    from test_immich import ALBUM, prepare_immich

    from postcardscene.connections.attempt import Attempt
    from postcardscene.immich.activation import Review, maintain
    from postcardscene.immich.schedule import Schedule
    from postcardscene.immich.selection import Selection
    from postcardscene.runtime.schedule import ScheduleWorker

    db, stop = catalog[0], threading.Event()
    schedule = ScheduleWorker(db, None, stop)
    schedule._publish(state="ready", desired_active=True, applied_active=True)
    owner = Connections(db, stop, schedule)
    owner.grants = {}
    saved = prepare_immich(monkeypatch)
    with db.transaction(write=True) as session:
        records.save(session, None, saved)

    def unauthorized(attempt, packet):
        attempt.result = dict(reason="auth")

    monkeypatch.setattr(Attempt, "run", unauthorized)
    fields = dict(owner="editor", login="session", show="1", digest="draft")
    review = owner.review = Review(owner, fields)
    item = Selection(saved.instance, "IMAGE", "album", album=ALBUM)
    now = time.monotonic()
    entry = review.entries[item.instance] = Schedule(saved, [item], owner.pages, now)
    active = owner.entries[item.instance] = Schedule(
        saved, [item], owner.pages, now + 60
    )
    owner.dispatch(now)
    job = owner.jobs["@" + item.instance]
    job.thread.join(1)
    assert job.result == dict(reason="auth")

    # The worker has finished, but its result still needs final admission.
    if first == "sleep":
        schedule._publish(desired_active=False)
        schedule._publish(desired_active=True)
    elif first == "cancel":
        owner.command("show", dict(fields, action="cancel", handle=review.handle), b"")
        maintain(owner)
        assert job.cancel.is_set() and owner.review is None
        owner.review = Review(owner, fields)
        owner.review.entries[item.instance] = Schedule(saved, [item], owner.pages, now)

    collector = threading.Thread(target=owner.collect, daemon=True)
    collector.start()
    collector.join(1)
    assert not collector.is_alive()
    assert not owner.jobs
    if first != "completion":
        assert active.timers[item].reason == entry.timers[item].reason == "pending"
        assert owner.review.state == "checking"
        return
    assert entry.timers[item].reason == "auth"
    assert active.timers[item].reason == "auth"
    assert review.state == "unavailable"
    schedule._publish(desired_active=False)
    fields.update(action="confirm", handle=review.handle)
    with pytest.raises(records.Fault, match="sleep"):
        owner.command("show", fields, b"")
    schedule._publish(desired_active=True)
    with pytest.raises(records.Fault, match="expired"):
        owner.command("show", fields, b"")


def test_saved_capacity_released_to_periodic_first(catalog, monkeypatch):
    from test_immich import ALBUM, prepare_immich

    from postcardscene.connections.attempt import Attempt
    from postcardscene.immich.schedule import Schedule
    from postcardscene.immich.selection import Selection

    db = catalog[0]
    owner = Connections(db, threading.Event())
    owner.grants = {}
    one = prepare_immich(monkeypatch)
    two = records.prepare(None, "Gallery", True, one.config, b"fixture")
    project = records.prepare(None, "Issues", True, CONFIG, b"")
    with db.transaction(write=True) as session:
        for saved in (one, two, project):
            records.save(session, None, saved)
    owner.scan(0)
    owner.entries[project.instance].due = 1
    for saved in (one, two):
        item = Selection(saved.instance, "IMAGE", "album", album=ALBUM)
        owner.entries[saved.instance] = Schedule(saved, [item], owner.pages, 0)
    starts = []

    def start(job):
        starts.append(job.saved.name)
        job.result = dict(reason="timeout")

    monkeypatch.setattr(Attempt, "start", start)
    release = threading.Event()

    def immich(job, packet):
        start(job)
        if job.saved == one:
            release.wait(3)

    monkeypatch.setattr(Attempt, "run", immich)
    owner.dispatch(0)
    try:
        owner.jobs[two.instance].thread.join(1)
        owner.dispatch(1)
        assert sorted(starts) == ["Gallery", "Photos"]
        owner.collect()
        owner.dispatch(time.monotonic() + 120)
        assert starts[-1] == "Issues" and len(starts) == 3
    finally:
        release.set()
        owner.jobs[one.instance].thread.join(1)


def test_periodic_listener_sleep_and_wake(tmp_path, monkeypatch):
    import json
    import subprocess
    import sys

    from postcardscene.connections import ipc
    from postcardscene.connections.attempt import Attempt
    from postcardscene.runtime.schedule import ScheduleWorker

    db = Database(tmp_path / "db")
    upgrade_database(db.path)
    saved = records.prepare(None, "Issues", True, CONFIG, b"")
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
    children = []
    launch = threading.Event()

    def spawn():
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(20)"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        children.append(child)
        launch.set()
        return child

    monkeypatch.setattr(Attempt, "spawn", staticmethod(spawn))
    monkeypatch.setattr(ipc, "peer", lambda *_: True)
    monkeypatch.setattr(ipc, "PATH", tmp_path / "test.sock")
    stop = threading.Event()
    schedule = ScheduleWorker(db, None, stop)
    schedule._publish(state="ready", desired_active=True, applied_active=True)
    owner = Connections(db, stop, schedule)
    owner.start()
    try:
        assert launch.wait(3)
        launch.clear()
        draft = dict(owner="login", config=CONFIG, instance="", revision="")
        with db.transaction(write=True):
            for _ in range(2):
                reply = ipc.call("test", **draft)
                assert reply["reason"] == "waiting"
                if not _:
                    with pytest.raises(records.Fault, match="expired"):
                        ipc.call("cancel", handle=reply["handle"], owner="login")
            schedule._publish(desired_active=False)
            with pytest.raises(records.Fault, match="sleep"):
                ipc.call("poll", handle=reply["handle"], owner="login")
            children[0].wait(timeout=1)
        schedule._publish(desired_active=True)
        assert launch.wait(2)
        key = saved.instance + saved.revision
        assert (
            ipc.call("observations", bindings=json.dumps([key]))[key]["state"]
            == "unavailable"
        )
        assert len(children) == 2
    finally:
        stop.set()
        owner.join()
    assert all(child.poll() is not None for child in children)


@pytest.mark.parametrize("refusal", [False, True])
def test_completed_weather_behind_writer(catalog, monkeypatch, refusal):
    from test_weather import CONFIG, START, observation

    from postcardscene.runtime import connections

    db = catalog[0]
    saved = records.prepare(None, "Weather", True, CONFIG, b"")
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
    owner = Connections(db, threading.Event())
    owner.grants = {}
    owner.scan(0)
    entry = owner.entries[saved.instance]
    success = dict(reason="ok", weather=observation())
    if refusal:
        assert entry.next_leg(0, 0) == w.OPEN
        entry.complete(success, 1, START + 1)

    def completed(job):
        job.result = dict(reason="auth") if refusal else success

    monkeypatch.setattr(connections.Attempt, "start", completed)
    now = entry.due
    monkeypatch.setattr(time, "monotonic", lambda: now)
    monkeypatch.setattr(time, "time", lambda: START + now)
    owner.dispatch(now)
    now = 901 if refusal else 1
    with db.transaction(write=True):
        owner.supervise()
        owner.settle()
        assert owner.local(saved.instance, saved.revision) is None
    now = 911 if refusal else 8
    owner.settle()
    if refusal:
        owner.dispatch(now)
        status = entry.snapshot(now, START + now)
        assert (status["reason"], status["state"], status["next"]) == (
            "auth",
            "unavailable",
            None,
        )
    else:
        status = entry.snapshot(2701, START + 2701)
        assert status["remaining"] == 0
        assert status["success"] == START + 1 and entry.due == 901


def test_search_between_saved_legs(catalog, monkeypatch):
    import json

    from test_weather import PLACE, observation

    from postcardscene.connections.attempt import Attempt

    monkeypatch.setattr(records.files, "key", lambda: bytes(32))
    config = w.configuration(PLACE, [w.OPEN, w.PIRATE], 15)
    saved = records.prepare(None, "Weather", True, config, b"synthetic")
    db = catalog[0]
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
    owner = Connections(db, threading.Event())
    owner.grants = {}
    seen = []

    def start(job):
        member = json.loads(job.packet.partition(b"\n")[0])[0]["operation"]
        seen.append(member)
        job.result = {
            w.OPEN: dict(reason="timeout"),
            w.SEARCH: dict(reason="ok", choices=[PLACE]),
            w.PIRATE: dict(
                reason="ok",
                weather=observation() | dict(supplier=w.PIRATE, backup=True),
            ),
        }[member]

    monkeypatch.setattr(Attempt, "start", start)
    owner.scan(time.monotonic())
    owner.dispatch(time.monotonic())
    fields = dict(
        owner="visit", instance="", config=dict(operation=w.SEARCH, query="Berlin")
    )
    waiting = owner.command("test", fields, b"")
    assert waiting["reason"] == "waiting" and seen == [w.OPEN]
    owner.supervise()
    owner.settle()
    owner.dispatch(time.monotonic())
    owner.supervise()
    owner.settle()
    assert owner.poll("poll", dict(owner="visit", handle=waiting["handle"]))[
        "choices"
    ] == [PLACE]
    with pytest.raises(records.Fault, match="saved_busy"):
        owner.command("test", fields, b"")
    owner.dispatch(time.monotonic())
    owner.supervise()
    owner.settle()
    assert seen == [w.OPEN, w.SEARCH, w.PIRATE]
    assert owner.read(saved)["weather"]["supplier"] == w.PIRATE


def test_unconfirmed_final_drain_stops_admission(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys

    from postcardscene.connections.attempt import Attempt

    db = Database(tmp_path / "db")
    upgrade_database(db.path)
    with db.transaction(write=True) as session:
        for name in ("One", "Two"):
            records.save(session, None, records.prepare(None, name, True, CONFIG, b""))
    # Another open writer prevents EOF even after the helper has exited.
    read, write = os.pipe()
    children = []

    def spawn():
        child = subprocess.Popen(
            [sys.executable, "-c", "pass"], stdin=subprocess.PIPE, stdout=write
        )
        child.stdout = os.fdopen(os.dup(read), "rb")
        children.append(child)
        return child

    monkeypatch.setattr(Attempt, "spawn", staticmethod(spawn))
    stop = threading.Event()
    owner = Connections(db, stop)
    owner.path = tmp_path / "test.sock"
    try:
        owner.start()
        assert stop.wait(3)
    finally:
        stop.set()
        try:
            with pytest.raises(RuntimeError):
                owner.join()
        finally:
            os.close(read)
            os.close(write)
    assert owner.failure == "cleanup_failed" and len(children) == 1


@pytest.mark.parametrize(
    "providers,prior", [([w.PIRATE], 11), ([w.OPEN], 59), ([w.PIRATE, w.OPEN], 11)]
)
def test_last_saved_weather_start(catalog, monkeypatch, providers, prior):
    from test_weather import PLACE, observation

    from postcardscene.connections.attempt import Attempt

    monkeypatch.setattr(records.files, "key", lambda: bytes(32))
    config = w.configuration(PLACE, providers, 15)
    token = b"synthetic" if w.PIRATE in providers else b""
    saved = records.prepare(None, "Weather", True, config, token)
    db = catalog[0]
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
    owner = Connections(db, threading.Event())
    owner.grants = {}
    now = 100
    monkeypatch.setattr(time, "monotonic", lambda: now)
    primary, supplier = providers[0], providers[-1]
    for _ in range(prior):
        owner.budget.charge(primary, now)

    def start(job):
        if job.member != supplier:
            job.result = dict(reason="auth")
        else:
            job.result = dict(
                reason="ok", weather=observation() | dict(supplier=supplier)
            )

    monkeypatch.setattr(Attempt, "start", start)
    owner.scan(now)
    for member in providers:
        owner.dispatch(now)
        assert owner.active and owner.active.member == member
        owner.supervise()
        owner.settle()
    status = owner.local(saved.instance, saved.revision)
    assert status["state"] == "fresh" and status["weather"]["supplier"] == supplier
    assert status["members"][supplier]["reason"] == "ok"
    if primary != supplier:
        assert status["members"][primary]["reason"] == "auth"
    assert len(owner.budget.starts) == prior + len(providers)
    now += 900
    owner.dispatch(now)
    if providers == [w.PIRATE]:
        assert owner.active is None
        now += 2700
        owner.dispatch(now)
    assert owner.active and owner.active.member == supplier


def test_refused_search_does_not_extend_immich_wait(catalog, monkeypatch):
    from test_immich import prepare_immich

    owner = Connections(catalog[0], threading.Event())
    owner.grants = {}
    monkeypatch.setattr(owner, "launch", lambda *args: None)
    now = 100
    monkeypatch.setattr(time, "monotonic", lambda: now)
    settings = prepare_immich(monkeypatch).config
    enroll = dict(
        owner="visit",
        instance="",
        config=dict(settings=settings, approved=[], save=False),
    )
    search = dict(
        owner="visit", instance="", config=dict(operation=w.SEARCH, query="Berlin")
    )
    assert owner.command("immich", enroll, b"fixture")["handle"]
    with pytest.raises(records.Fault, match="busy"):
        owner.command("test", search, b"")
    owner.cancel_test()
    owner.budget.hold(w.SEARCH, 200)
    for now in (100.4, 100.8):
        assert owner.command("test", search, b"")["reason"] == "limit"
        assert owner.test is None and owner.active is None
        with pytest.raises(records.Fault, match="busy"):
            owner.command("immich", enroll, b"fixture")
    now = 101
    assert owner.command("immich", enroll, b"fixture")["handle"]
