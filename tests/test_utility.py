"""Integration checks for moving utility output."""

from test_canvas_video_browser import browser as browser
from test_static_canvas import action, machine_at, repeated_pair

from postcardscene import domain as d
from postcardscene.settings import select_sequence


def test_change_running_selection_to_unavailable(catalog, browser):
    controller, surfaces, _ = browser
    db, policy = repeated_pair(catalog)
    now = [0]
    state = machine_at(db, policy, surfaces, now)
    action(state, "next")
    assert state.content
    with db.transaction(write=True) as session:
        widget = d.create_widget(
            session,
            name="Missing",
            kind="image",
            configuration={},
            enabled=False,
            source_id=catalog[1],
        )
        scene = d.create_scene(
            session, name="Missing", layout="single", placements=[("main", widget.id)]
        )
        seq = d.create_sequence(
            session, name="Missing", mode="ordered", memberships=[(scene.id, None)]
        )
        select_sequence(session, seq.id)
    now[0] += state.remaining + 1
    state.execute(state.tick, lambda: False)
    assert state.static.saver


def test_ordered_save_source_changes_and_restore(catalog):
    import pytest
    from test_weather import CONFIG

    from postcardscene import saver
    from postcardscene.connections import records

    db = catalog[0]
    saved = records.prepare(None, "Berlin", True, CONFIG, b"")
    row = dict(
        kind="weather",
        binding=saved.instance + saved.revision,
        options=dict(units="F", place=False, icon=False, today=True, humidity=True),
    )
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
        source_id = records.current(session, saved.instance, saved.revision)[0].id
        initial = saver.snapshot(session)["revision"]
        saver.replace(session, initial, [row, {"kind": "date"}])
    with db.transaction(write=True) as session:
        revision = saver.snapshot(session)["revision"]
        with pytest.raises(records.Fault, match="conflict"):
            saver.replace(session, initial, [])
        for bad in (
            [row, row],
            [row] * 5,
            [dict(kind="clock", extra=1)],
            [dict(kind="feed")],
            [row | dict(options=row["options"] | dict(place=1))],
        ):
            with pytest.raises(ValueError):
                saver.replace(session, revision, bad)
        with pytest.raises(d.DomainError):
            records.save(
                session, saved, records.prepare(saved, "Berlin", False, CONFIG, b"")
            )
        renamed = records.prepare(saved, "New name", True, CONFIG, b"")
        records.save(session, saved, renamed)
    with db.transaction(write=True) as session:
        with pytest.raises(records.Fault, match="conflict"):
            saver.replace(session, revision, [row])
        rows = saver.snapshot(session)["rows"]
        assert rows[0]["binding"] == saved.instance + renamed.revision
        records.revoke(session, all_connections=True)
    with db.transaction(write=True) as session:
        restored = saver.snapshot(session)
        assert restored["revision"] != revision
        weather, date = restored["rows"]
        assert date == {"kind": "date"}
        assert (
            weather["options"] == row["options"]
            and weather["error"] == "review"
            and not weather["binding"]
        )
        saver.replace(session, restored["revision"], [date])
        d.remove_source(session, source_id)


def test_location_identity_survives_loss_and_refit(browser):
    from time import monotonic
    from types import SimpleNamespace

    from test_canvas_video_browser import cdp
    from test_static_canvas import evaluate
    from test_weather import PLACE

    from postcardscene import saver

    controller, _, _ = browser
    controller.show_utility("UTC", cancelled=lambda: False)
    cdp(
        controller,
        "Emulation.setDeviceMetricsOverride",
        dict(width=1440, height=1080, deviceScaleFactor=1, mobile=False),
    )

    def row(name, code, i, region=None):
        place = PLACE | dict(name=name, country_code=code, id=i, admin1=region)
        source = SimpleNamespace(
            configuration=dict(place=place), instance="abcd" + str(i) * 60
        )
        return dict(
            kind="weather",
            identity=saver.identity(source),
            options=dict(units="C", place=False, icon=True, today=True, humidity=False),
            packet=dict(
                fresh=0,
                remaining=90,
                weather=dict(
                    temperature=18,
                    condition="Clear",
                    supplier="pirate",
                    backup=True,
                    zone="UTC",
                ),
            ),
        )

    def paint(*rows):
        controller.weather(None, dict(rows=rows), monotonic(), cancelled=lambda: False)
        return evaluate(
            controller,
            "Array.from(document.querySelectorAll('canvas'), c=>[c.width,c.height,c.getAttribute('aria-label')])",
        )

    a, b, c, dub = (
        row("Athens", "GR", 1),
        row("Berlin", "DE", 2),
        row("Paris", "FR", 3),
        row("Dublin", "IE", 4),
    )
    cards = paint(a, b, c, dub)
    assert len(cards) == 4
    for (width, height, label), name in zip(
        cards, ("Athens, GR", "Berlin, DE", "Paris, FR", "Dublin, IE"), strict=True
    ):
        assert (width, height) == (864, 196)
        assert label.startswith(name) and "Clear" not in label
        assert all(
            t in label
            for t in (
                "18°C",
                "Stale",
                "Backup",
                "pirateweather.net",
                "DataSources/",
                "GeoNames",
                "geonames.org/export/",
            )
        )
    lost = a | dict(packet=None)
    first = paint(lost, b, c, dub)[0]
    assert first[:2] == [864, 266] and "Clear" in first[2]
    assert paint(b, lost)[0][2].startswith("Berlin, DE")
    assert paint(b, a)[0][2].startswith("Berlin, DE")
    assert "Berlin" not in paint(b)[0][2]
    x, y = row("Springfield", "US", 5, "Illinois"), row("Ｓpringfield", "US", 6, "Ohio")
    assert "Illinois" in paint(x, y)[0][2]
    z = row("springfield", "US", 5, "Illinois")
    z["identity"]["code"] = "abcdf" + "0" * 59
    assert "GeoNames #5 · Source abcd5" in paint(x, z | dict(packet=None))[0][2]
    long = row("W" * 120 + "X", "DE", 7)
    assert len(paint(long, b)) == 1
    assert not paint(long, row("W" * 120 + "Y", "DE", 8))
    assert evaluate(controller, "!!document.querySelector('time + #date')")


def test_saver_rechecks_pending_receipts_and_never_renews_a_busy_lease(
    catalog, monkeypatch
):
    import time
    from threading import Event

    from test_weather import CONFIG, observation

    from postcardscene import saver
    from postcardscene.connections import records, weather
    from postcardscene.runtime import weather as delivery
    from postcardscene.runtime.connections import Connections

    db = catalog[0]
    saved = records.prepare(None, "Berlin", True, CONFIG, b"")
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
        row = dict(
            kind="weather",
            binding=saved.instance + saved.revision,
            options=dict(
                units="C", place=True, icon=False, today=False, humidity=False
            ),
        )
        saver.replace(session, saver.snapshot(session)["revision"], [row])
    owner = Connections(db, Event())
    owner.grants = {}
    owner.scan(time.monotonic())
    entry = owner.entries[saved.instance]
    entry.tried = [weather.OPEN]
    entry.complete(
        dict(reason="ok", weather=observation()), time.monotonic(), time.time()
    )
    view = delivery.UtilityView(db, owner)
    now = 0
    monkeypatch.setattr(delivery, "monotonic", lambda: now)
    frames = []

    class Screen:
        def weather(self, url, packet, started, *, cancelled):
            frames.append(packet["rows"])

    screen = Screen()
    view.update(screen, lambda: False)
    assert frames[0][0]["packet"]["weather"]
    now = 1
    with owner.lock:
        view.update(screen, lambda: False)
        assert len(frames) == 1
    now = view.poll_at
    view.update(screen, lambda: False)
    assert frames[-1][0]["packet"]["weather"]
    with db.transaction(write=True) as session:
        saver.replace(
            session, saver.snapshot(session)["revision"], [{"kind": "date"}, row]
        )
    with owner.lock:
        for _ in range(2):
            now = view.poll_at
            count = len(frames)
            view.update(screen, lambda: False)
            assert len(frames) == count
            now += 0.34
            view.update(screen, lambda: False)
            date, unavailable = frames[-1]
            assert date["kind"] == "date"
            assert unavailable["kind"] == "weather" and unavailable["packet"] is None
    now = view.poll_at
    view.update(screen, lambda: False)
    assert frames[-1][1]["packet"]["weather"]
    local = owner.local

    def detach(*args, **kwargs):
        packet = local(*args, **kwargs)
        with db.transaction(write=True) as session:
            saver.replace(session, saver.snapshot(session)["revision"], [])
        return packet

    monkeypatch.setattr(owner, "local", detach)
    now = view.poll_at
    view.update(screen, lambda: False)
    assert frames[-1] == [] and not owner.jobs
