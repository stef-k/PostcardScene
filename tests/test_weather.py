"""Weather at the request, cache and actual presentation boundaries."""

import threading
import time
from datetime import UTC, datetime

import pytest
from test_canvas_video_browser import browser as browser
from test_canvas_video_browser import cdp
from test_static_canvas import action, evaluate, fit_pair, machine_at

from postcardscene import domain as d
from postcardscene import rich_scenes as rich
from postcardscene import saver
from postcardscene.connections import forecast, records
from postcardscene.connections import weather as w
from postcardscene.connections.rounds import Budget, WeatherEntry
from postcardscene.runtime.connections import Connections
from postcardscene.runtime.presentation import Outcome
from postcardscene.settings import select_sequence

PLACE = w.place(
    dict(
        name="Berlin",
        id=17,
        country_code="US",
        timezone="America/New_York",
        latitude=40.71283,
        longitude=-74.00602,
    )
)
CONFIG = w.configuration(PLACE, [w.OPEN], 15)
START = int(datetime(2026, 10, 31, 4, tzinfo=UTC).timestamp())


def meteo(now=START):
    return dict(
        utc_offset_seconds=-14400,
        current=dict(time=now, temperature_2m=-2.5),
        current_units=dict(time="unixtime", temperature_2m="°C"),
        daily=dict(
            time=[START, START + 86400],
            temperature_2m_min=[-4, 2],
            temperature_2m_max=[0, 5],
        ),
        daily_units=dict(
            time="unixtime", temperature_2m_min="°C", temperature_2m_max="°C"
        ),
    )


def pirate_sample():
    return dict(
        flags=dict(units="si"),
        latitude=40.7128,
        longitude=-74.0060,
        timezone=PLACE["timezone"],
        currently=dict(time=START, temperature=10, humidity=0.705, icon="clear-day"),
        daily=dict(
            data=[dict(time=START + i * 86400, temperatureMin=-999) for i in range(2)]
        ),
    )


def observation():
    return forecast.normalize(meteo(), CONFIG | dict(operation=w.OPEN), START, START)[
        "weather"
    ]


def test_forecast_contract():
    c = CONFIG | dict(operation=w.OPEN)
    assert w.request(c, b"")[1].startswith(
        "/v1/forecast?latitude=40.71283&longitude=-74.00602&timezone=America%2FNew_York&"
    )
    assert (
        w.request(dict(operation=w.SEARCH, query=" A & B "), b"")[1]
        == "/v1/search?name=A+%26+B&count=5&format=json&language=en"
    )
    b = observation()
    assert b["humidity"] is b["condition"] is None
    assert b["daily"]["2026-11-01"]["range"] == [2, 5]
    for values in ([1], [1, 6], [False, 1]):
        data = meteo()
        data["daily"]["temperature_2m_min"] = values
        with pytest.raises(ValueError):
            forecast.normalize(data, c, START, START)
    c = w.configuration(PLACE, [w.OPEN, w.PIRATE], 15) | dict(operation=w.PIRATE)
    host, path, headers = w.request(c, b"synthetic")
    assert (
        host == "https://api.pirateweather.net:443"
        and headers["apikey"] == b"synthetic"
    )
    assert (
        path
        == "/forecast/placeholder/40.71283,-74.00602?units=si&blocks=currently%2Cdaily%2Cflags&daily_indices=0%2C1"
    )
    data = pirate_sample()
    b = forecast.normalize(data, c, START, START)["weather"]
    assert b["backup"] and b["humidity"] == 71 and b["condition"] == "Clear"
    assert b["daily"]["2026-11-01"]["range"] is None
    with pytest.raises(ValueError):
        forecast.normalize(data | dict(latitude=40.713), c, START, START)
    data["timezone"] = "UTC"
    data["daily"]["data"] = [dict(time=START + i * 86400 - 14400) for i in range(2)]
    assert forecast.normalize(data, c, START, START)["weather"]["zone_mismatch"]


@pytest.mark.parametrize("recovery", [45, 60])
def test_ordered_recovery(monkeypatch, recovery):
    monkeypatch.setattr(records.files, "key", lambda: bytes(32))
    c = w.configuration(PLACE, [w.OPEN, w.PIRATE], 15)
    saved = records.prepare(None, "Weather", True, c, b"synthetic")
    entry = WeatherEntry(saved, 0)
    seen = []
    for minute in range(0, recovery + 1, 15):
        now = minute * 60
        assert entry.due == now
        while entry.due <= now:
            member = entry.next_leg(now, 0)
            assert member
            seen.append((minute, member))
            entry.budget.charge(member, now)
            if member == w.OPEN and minute < recovery:
                result = (
                    dict(reason="limit", delay=2100)
                    if recovery == 45
                    else dict(reason="timeout")
                )
            else:
                result = dict(reason="ok", weather=dict(supplier=member))
            entry.budget.finish(member, result, now)
            entry.complete(result, now, now)
        assert entry.snapshot(now, now)["weather"]["supplier"] == member
    expected = [(0, w.OPEN), (0, w.PIRATE), (15, w.PIRATE)]
    if recovery == 45:
        # The primary is blocked until +35. Skipping it at +30 cannot renew the hold.
        expected += [(30, w.PIRATE), (45, w.OPEN)]
    else:
        expected += [(30, w.OPEN), (30, w.PIRATE), (45, w.PIRATE), (60, w.OPEN)]
    assert seen == expected
    assert entry.snapshot(now + 2699, now)["state"] == "stale"
    assert not entry.snapshot(now + 2700, now)["weather"]


def test_weather_quotas():
    budget = Budget()
    for i in range(12):
        budget.charge(w.PIRATE, i)
        budget.finish(w.PIRATE, dict(reason="ok"), i)
    assert budget.eligible(w.PIRATE, 12, True) == 3602
    assert budget.eligible(w.PIRATE, 12) == 3600
    budget.finish(w.PIRATE, dict(reason="limit", delay=7200), 12)
    assert budget.eligible(w.PIRATE, 3600) == 7212


def test_photo_and_saver(catalog, browser, monkeypatch):
    controller, surfaces, _ = browser
    db, policy, _ = fit_pair(catalog)
    saved = records.prepare(None, "Weather", True, CONFIG, b"")
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
        from sqlalchemy import update

        from postcardscene.catalog import MediaItem

        session.execute(update(MediaItem).values(display_width=40, display_height=100))
        key = saved.instance + saved.revision
        saver.replace(
            session,
            saver.snapshot(session)["revision"],
            [
                dict(
                    kind="weather",
                    binding=key,
                    options=dict(
                        units="F", place=True, icon=True, today=True, humidity=False
                    ),
                )
            ],
        )
        photo = dict(
            box=rich.FULL,
            opacity=100,
            fit="contain",
            widget=rich.copy_widget(session, d.list_widgets(session)[0]),
        )
        card = dict(
            box=[200, 200, 6000, 5500],
            fit=None,
            opacity=85,
            widget=dict(
                kind="weather",
                name="Weather",
                source=key,
                picks=None,
                configuration=dict(
                    units="C", place=True, icon=True, today=True, humidity=False
                ),
            ),
        )
        scene = dict(
            name="Weather",
            layout="custom",
            layers=[photo, card],
            transition="cut",
            seconds=30,
            override=None,
        )
        sid = rich.insert_scene(session, scene, rich.resolve_sources(session, [scene]))
        seq = d.create_sequence(
            session, name="Weather", mode="ordered", memberships=[(sid, None)]
        )
        select_sequence(session, seq.id, reviewed_rich=True)
    owner = Connections(db, threading.Event())
    owner.grants = {}
    owner.scan(time.monotonic())
    entry = owner.entries[saved.instance]

    def publish(age):
        entry.tried = [w.OPEN]
        entry.complete(
            dict(reason="ok", weather=observation()),
            time.monotonic() - age,
            time.time() - age,
        )

        owner.freeze(entry)

    publish(0)
    state = machine_at(db, policy, surfaces, [0.0])
    state.presenter.bind_connections(owner)
    controller.blank()
    cdp(
        controller,
        "Emulation.setDeviceMetricsOverride",
        dict(width=1920, height=1080, deviceScaleFactor=1, mobile=False),
    )
    assert action(state, "next") == Outcome.OK
    before = state.remaining, state.planner.history, state.static.exposure.starts.copy()
    assert ("weather",) in before[2]
    label = "document.querySelector('canvas')?.getAttribute('aria-label')||''"
    assert "-3°C" in evaluate(controller, label)
    assert evaluate(controller, "window.photo=document.images[0];!!photo")
    for age, expected in [(920, "Stale"), (2701, ""), (0, "-3°C")]:
        publish(age)
        state.presenter._rich.weather.poll_at = 0
        state.presenter.snapshot(cancelled=lambda: False)
        text = evaluate(controller, label)
        assert expected in text if expected else not text
        assert evaluate(controller, "photo===document.images[0] && photo.complete")
        assert before == (
            state.remaining,
            state.planner.history,
            state.static.exposure.starts,
        )
    # Exercise the actual frame writer. On EAGAIN the retry must reselect
    # after withdrawal, even if the earlier packet was already encoded.
    from test_trusted_reveal_shutdown import SocketProbe

    connection = controller._control.connection
    socket = connection.socket
    send_text = connection.protocol.send_text
    frames = []

    def record(payload):
        if b"window.postcardWeather?." in payload:
            frames.append(payload)
        send_text(payload)

    def defer(frame, flags):
        if len(frames) == 1:
            owner.withdraw(saved.instance)
            raise BlockingIOError
        return socket.send(frame, flags)

    with monkeypatch.context() as patch:
        patch.setattr(connection.protocol, "send_text", record)
        patch.setattr(connection, "socket", SocketProbe(socket, defer))
        state.presenter._rich.weather.poll_at = 0
        state.presenter.snapshot(cancelled=lambda: False)
    assert len(frames) == 2 and b"Berlin" in frames[0] and b"Berlin" not in frames[1]
    assert not evaluate(controller, label)
    publish(0)
    for _ in range(2):
        state.presenter._rich.weather.poll_at = 0
        state.presenter.snapshot(cancelled=lambda: False)
        assert "-3°C" in evaluate(controller, label)
        time.sleep(1.1)
    assert "-3°C" in evaluate(controller, label)
    time.sleep(1.1)
    assert not evaluate(controller, label)
    assert evaluate(controller, "photo===document.images[0] && photo.complete")
    state.presenter.show_saver("UTC", cancelled=lambda: False)
    state.presenter.poll_saver(cancelled=lambda: False)
    assert "28°F" in evaluate(controller, label)
    with db.transaction(write=True) as session:
        saver.replace(session, saver.snapshot(session)["revision"], [])
    state.presenter._saver.poll_at = 0
    state.presenter.poll_saver(cancelled=lambda: False)
    assert not evaluate(controller, label)
    assert evaluate(controller, "document.querySelector('time').textContent")


@pytest.fixture
def weather_ui(sources_ui, monkeypatch):
    app, client, db, _, _ = sources_ui
    base = "http://127.0.0.1:8080"
    client.set_cookie(
        app.config["SESSION_COOKIE_NAME"],
        client.get_cookie(app.config["SESSION_COOKIE_NAME"]).value,
        domain="127.0.0.1",
    )
    monkeypatch.setattr(records.files, "key", lambda: bytes(32))
    return client, db, base


@pytest.mark.parametrize(
    "providers", [[w.PIRATE], [w.PIRATE, w.OPEN], [w.OPEN, w.PIRATE]]
)
def test_reopen_weather_provider_order(weather_ui, providers):
    import re

    client, db, base = weather_ui
    saved = records.prepare(
        None,
        "Weather",
        True,
        w.configuration(PLACE, providers, 15),
        b"synthetic-marker",
    )
    with db.transaction(write=True) as session:
        records.save(session, None, saved)

    page = client.get(f"/sources/connections/{saved.instance}", base_url=base)
    assert page.status_code == 200
    assert "synthetic-marker" not in page.text
    for index, role in enumerate(("primary", "backup")):
        options = re.search(
            f'<select[^>]*name="{role}"[^>]*>(.*?)</select>', page.text, re.S
        )[1]
        assert (
            re.findall(r'<option value="([^"]+)"\s+selected', options)
            == providers[index : index + 1]
        )


def test_scoped_search_save_and_restore(weather_ui, monkeypatch):
    import re

    from postcardscene.connections import ipc
    from postcardscene.runtime import connections

    client, db, base = weather_ui
    path = "/sources/connections"
    page = client.get(path + "/weather", base_url=base)
    fields = {
        name: re.search(f'name="{name}"[^>]*value="([^"]+)"', page.text)[1]
        for name in ("csrf_token", "nonce")
    }
    owner = Connections(db, threading.Event())
    owner.grants = {}
    sent = []

    def receive(job, packet):
        import json

        head, _, token = packet.partition(b"\n")
        config = json.loads(head)[0]
        member = config["operation"]
        sent.append((member, token))
        job.result = (
            dict(reason="ok", choices=[PLACE.copy()])
            if member == w.SEARCH
            else dict(reason="ok", weather=observation())
        )

    monkeypatch.setattr(
        connections.Attempt, "start", lambda job: receive(job, job.packet)
    )

    def call(op, token=b"", **kwargs):
        if op == "poll":
            owner.supervise()
            owner.settle()
        return owner.command(op, kwargs, token)

    monkeypatch.setattr(ipc, "call", call)

    def post(op, **extra):
        r = client.post(
            path,
            base_url=base,
            headers={"Origin": base},
            data=fields | extra | dict(op=op),
        )
        assert "synthetic-marker" not in r.text
        return r.json

    assert post("search", query="Berlin")["error"] == "permission"
    handle = post("search", query="Berlin", permission="yes")["handle"]
    assert post("search", query="Berlin", permission="yes")["error"] == "busy"
    choice = post("poll", handle=handle)["choices"][0]["choice"]
    fields.update(
        name="Weather",
        choice=choice,
        minutes="15",
        primary=w.OPEN,
        backup=w.PIRATE,
        consent0=w.OPEN,
        enabled="y",
        token="synthetic-marker",
    )
    assert post("save", nonce="different")["error"] == "choice"
    assert post("save", choice=choice + "bad")["error"] == "choice"
    assert post("save")["error"] == "consent1"
    fields.update(consent1=w.PIRATE)
    handle = post("test", member=w.OPEN)["handle"]
    assert post("poll", handle=handle)["weather"]["supplier"] == w.OPEN
    assert sent == [(w.SEARCH, b""), (w.OPEN, b"")]
    key = post("save")["binding"]
    fields.update(instance=key[:64], revision=key[64:])
    with db.transaction(write=True) as session:
        source, _, saved = records.current(session, key[:64], key[64:])
        assert source.configuration["place"] == PLACE
        assert saved.secret() == b"synthetic-marker"
        saver.replace(
            session,
            saver.snapshot(session)["revision"],
            [
                dict(
                    kind="weather",
                    binding=key,
                    options=dict(
                        units="C", place=True, icon=True, today=True, humidity=False
                    ),
                )
            ],
        )
        with pytest.raises(d.DomainError):
            d.remove_source(session, source.id)
        records.revoke(session, all_connections=True)
        session.flush()
        fields["revision"] = session.get(records.Binding, source.id).revision
        assert records.current(session, key[:64], fields["revision"])[2].review
    for op in ("search", "test", "retry", "status"):
        assert post(op)["error"] == "review"
    assert post("sample", binding=key)["error"] == "conflict"


def test_last_allowed_pirate_read_and_refusal(monkeypatch):
    from types import SimpleNamespace

    from postcardscene.connections import fetch

    monkeypatch.setattr(records.files, "key", lambda: bytes(32))
    config = w.configuration(PLACE, [w.PIRATE, w.OPEN], 15)
    saved = records.prepare(None, "Weather", True, config, b"synthetic")
    entry = WeatherEntry(saved, 0)
    final = dict(reason="ok", weather=dict(supplier=w.PIRATE))
    response = SimpleNamespace(
        status_code=200, headers={"RateLimit-Remaining": "0", "RateLimit-Reset": "7200"}
    )
    monkeypatch.setattr(fetch, "result", lambda *args: final.copy())
    answer = fetch.weather_result(response, dict(operation=w.PIRATE), 0)
    assert entry.next_leg(0, 0) == w.PIRATE
    entry.budget.finish(w.PIRATE, answer, 0)
    entry.complete(answer, 0, 0)
    assert entry.snapshot(0, 0)["weather"] == final["weather"]
    assert entry.budget.eligible(w.PIRATE, 900, True) == 7200
    assert entry.next_leg(900, 0) == w.OPEN
    entry.complete(dict(reason="auth"), 900, 900)
    assert not entry.next_leg(900, 0) and entry.due == 7200
    assert entry.snapshot(900, 900)["state"] == "stale"
    assert entry.next_leg(7200, 0) == w.PIRATE
    entry.complete(dict(reason="auth"), 7200, 7200)
    assert not entry.next_leg(7200, 0) and entry.due == float("inf")
    entry.retry(7260)
    assert entry.next_leg(7260, 0) == w.PIRATE
    entry.complete(final, 7260, 7260)
    assert entry.next_leg(8160, 0) == w.PIRATE
    entry.complete(dict(reason="auth"), 8160, 8160)
    assert not entry.snapshot(8160, 8160)["weather"]
    assert entry.next_leg(8160, 0) == w.OPEN


@pytest.mark.parametrize("timeout", [True, False])
def test_exhausted_pirate_headers(monkeypatch, timeout):
    import json
    from unittest.mock import MagicMock

    import urllib3

    from postcardscene.connections import fetch

    config = w.configuration(PLACE, [w.PIRATE], 15) | dict(operation=w.PIRATE)
    data = json.dumps(pirate_sample()).encode()
    response = MagicMock(status_code=200)
    response.headers = {
        "Content-Type": "application/json",
        "RateLimit-Remaining": "0",
        "RateLimit-Reset": "600",
        "Retry-After": "7200",
    }
    response.raw.headers = {"Content-Length": str(len(data))}
    response.raw.read.return_value = data
    if timeout:
        response.raw.read.side_effect = urllib3.exceptions.ReadTimeoutError(
            None, "", ""
        )
    observed = []

    def report(seconds):
        response.raw.read.assert_not_called()
        observed.append(seconds)

    monkeypatch.setattr(time, "time", lambda: START)
    budget = Budget()
    budget.charge(w.PIRATE, 0)
    answer = fetch.weather_result(response, config, START, report)
    assert observed == [7200]
    budget.finish(w.PIRATE, answer, 1)
    assert answer["reason"] == ("timeout" if timeout else "ok")
    if not timeout:
        assert answer["weather"]["supplier"] == w.PIRATE
    assert [budget.eligible(w.PIRATE, 1, test) for test in (False, True)] == [
        7201,
        7201,
    ]


@pytest.mark.parametrize("stop", ["cancel", "epoch", "watchdog"])
def test_queued_pirate_embargo(catalog, monkeypatch, stop):
    import select
    import subprocess
    import sys
    from contextlib import nullcontext
    from types import SimpleNamespace

    from postcardscene.connections.attempt import Attempt
    from postcardscene.runtime import connections

    # Keep quota arithmetic exact while the subprocess uses real timeouts.
    now = 0.0
    clock = SimpleNamespace(monotonic=lambda: now, time=time.time)
    monkeypatch.setattr(connections, "time", clock)
    schedule = SimpleNamespace(connection_epoch=0)
    schedule.connection_admission = lambda: nullcontext(schedule.connection_epoch)
    owner = Connections(catalog[0], threading.Event(), schedule)
    config = w.configuration(PLACE, [w.PIRATE], 15)
    monkeypatch.setattr("postcardscene.connections.attempt.time", clock)
    monkeypatch.setattr("postcardscene.runtime.periodic.time", clock)

    def spawn():
        child = "import time,json; print('!'+json.dumps(dict(delay=7200)),flush=True);time.sleep(10)"
        return subprocess.Popen(
            [sys.executable, "-c", child], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

    monkeypatch.setattr(Attempt, "spawn", staticmethod(spawn))
    owner.weather_test(
        None, {"owner": "test"}, config.copy(), w.PIRATE, b"synthetic", 0
    )
    job = owner.active
    assert select.select([job.process.stdout], [], [], 2)[0]
    if stop == "cancel":
        owner.cancel_test()
    elif stop == "epoch":
        schedule.connection_epoch += 1
    else:
        job.deadline = 0
    now = 1.0
    owner.supervise()
    owner.settle()
    assert owner.test is None or owner.test["result"] == "timeout"
    owner.cancel_test()
    reply = owner.weather_test(
        None, {"owner": "test"}, config.copy(), w.PIRATE, b"synthetic", owner.epoch()
    )
    entry = WeatherEntry(SimpleNamespace(config=config), now, budget=owner.budget)
    assert (reply, entry.next_leg(now, owner.epoch())) == (
        dict(reason="limit", wait=7200),
        None,
    )
    assert entry.next_leg(now + 7199, owner.epoch()) is None
    assert entry.next_leg(now + 7200, owner.epoch()) == w.PIRATE


@pytest.mark.parametrize("refusal", [False, True])
def test_completed_weather_behind_writer(catalog, monkeypatch, refusal):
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
