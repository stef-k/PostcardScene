"""Cross-schedule observations and Show admission."""

from time import monotonic
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_canvas_video_browser import browser as browser
from test_immich import ALBUM, OTHER, OWNER, row, selection
from test_immich_playback import active

from postcardscene.immich import admission, api, preview
from postcardscene.immich.activation import Review
from postcardscene.immich.schedule import Schedule


def reviewing(owner, entry):
    owner.review = Review(
        owner, dict(owner="editor", login="session", show=1, digest="draft")
    )
    schedule = Schedule(entry.saved, entry.items, owner.pages, monotonic())
    owner.review.entries[entry.saved.instance] = schedule
    return schedule


@pytest.mark.parametrize("global_loss", [False, True])
def test_preview_loss_survives_successful_second_sample(monkeypatch, global_loss):
    item = selection(
        "individual", picks=[dict(asset=row(n=n)["id"], album=ALBUM) for n in (5, 6)]
    )
    other = selection("album", album=OTHER)
    owner, entry = active(item, other)
    review = reviewing(owner, entry)
    for walk in review.membership.start(entry.items, OWNER, 300, monotonic()):
        for n in range(5, 5 + (len(walk.picks) or 1)):
            walk.accept(
                dict(assets=dict(items=[row(n=n)], nextCursor=None)), monotonic()
            )
    grant = admission.pin(owner, 0, (item.instance, row()["id"]))
    monkeypatch.setattr(preview, "selection", lambda request: (item, "image"))
    monkeypatch.setattr(
        preview, "photo", lambda *a, **kw: SimpleNamespace(data=b"x", width=1, height=1)
    )
    monkeypatch.setattr(api.Client, "verify", Mock(return_value=(OWNER, False)))
    first = [row(isTrashed=True)] if global_loss else []
    monkeypatch.setattr(
        api.Client,
        "_read",
        Mock(
            side_effect=[
                dict(assets=dict(items=items, nextCursor=None))
                for items in (first, [row(n=6)])
            ]
        ),
    )
    monkeypatch.setattr(
        api.Client, "member", Mock(return_value=api.Asset.read(row(n=6)))
    )
    result = api.check(
        dict(origin="https://example.org", preview=dict(cell="0", pages=100)),
        [],
        b"",
        monotonic() + 5,
    )
    owner.test = dict(sample=True)
    owner.publish(
        "", SimpleNamespace(saved=entry.saved, started=monotonic(), result=result)
    )
    assert result["reason"] == "ok" and not admission.authorized(owner, grant)
    assert result["missing"] == "10"
    for schedule in entry, review:
        assert schedule.choose(item, monotonic()).identity[1] == row(n=6)["id"]
        assert bool(schedule.choose(other, monotonic())) != global_loss


def test_one_source_turn_fans_out_fresh_proofs_and_embargo():
    from threading import Event

    item = selection("album", album=ALBUM)
    owner, entry = active(item)
    prior = entry.membership.current[item].proof
    review = reviewing(owner, entry)
    saved = entry.saved
    saved.authorize = Mock()
    saved.secret = Mock()
    saved.approved = []
    owner.grants = None
    owner.saved = lambda fields: saved

    def launch(key, *args):
        owner.jobs[key] = SimpleNamespace(saved=saved, epoch=0, cancel=Event())

    owner.launch = launch
    now = monotonic()

    def turn(t, **result):
        owner.dispatch(t)
        assert len(owner.jobs) == 1
        key, job = owner.jobs.popitem()
        job.receipt = (t, 0)
        job.result = result
        owner.publish(key, job)

    turn(now, reason="ok", account=OWNER)
    turn(now + 1, reason="ok", assets=dict(items=[row()], nextCursor=None))
    assert (
        len(
            {
                prior,
                entry.membership.current[item].proof,
                review.membership.current[item].proof,
            }
        )
        == 3
    )
    owner.review = None
    turn(now + 302, reason="limit", delay=600)
    reviewing(owner, entry)
    owner.dispatch(now + 303)
    assert not owner.jobs
    owner.dispatch(now + 902)
    assert len(owner.jobs) == 1


def test_show_probes_only_cells_admitted_after_remote(monkeypatch):
    from postcardscene import rich_review
    from postcardscene.web.immich import local_plan

    owner, entry = active(selection("album", album=ALBUM))
    reviewing(owner, entry)
    review = owner.review
    cells = [("big", 1, 1, 4000, 3000), ("small", 1, 1, 4000, 2000)]
    review.local[7] = (None, cells)
    admission_plan = admission.Admission(owner, None)
    admission_plan.remaining = 8000000
    review.reserve_local(admission_plan, 7, "photo_strip", (1, 2), Mock())
    scene = dict(
        layers=[
            dict(widget=dict(kind="image", configuration={"immich": {}})),
            dict(widget=dict(kind="photo_strip", configuration={})),
        ]
    )
    local = local_plan(scene, [None, ("", Mock(), cells)], 1, review.admitted)

    def check(action, path, recursive, files, **kwargs):
        return dict(verified=files[0][0] == "big", width=4000, height=3000)

    monkeypatch.setattr(rich_review, "photos", check)
    with pytest.raises(ValueError, match="Layer 2"):
        rich_review.probe(scene, local, monotonic() + 5, client=Mock())
    assert local[1][2] == cells[1:]
    with pytest.raises(ValueError, match="conflict"):
        local_plan(scene, [None, ("", Mock(), cells[:1])], 1, review.admitted)


def test_show_reports_missing_positions_without_rejecting_survivors():
    item = selection(
        "individual", picks=[dict(asset=row(n=n)["id"], album=ALBUM) for n in (5, 6, 7)]
    )
    owner, entry = active(item)
    schedule = reviewing(owner, entry)
    review = owner.review
    review.positions[item] = (1, 2)
    (walk,) = schedule.membership.start([item], OWNER, 300, monotonic())
    for items in ([row()], [], [row(n=7)]):
        walk.accept(dict(assets=dict(items=items, nextCursor=None)), monotonic())
    schedule.timers[item].reason = "ok"
    assert review.complete() and review.missing == {"1/2": "010"}
    assert next(review.samples(item, "image")).asset_id == row()["id"]
    for n in (5, 7):
        schedule.membership.withdraw(row(n=n)["id"])
    with pytest.raises(ValueError, match="unavailable"):
        review.complete()
    assert review.failure == "no_matches"


def test_failed_show_membership_identifies_scene_and_layer():
    from postcardscene.immich.activation import command

    item = selection("album", album=ALBUM)
    owner, entry = active(item)
    schedule = reviewing(owner, entry)
    review = owner.review
    review.positions[item] = (2, 3)
    schedule.timers[item].reason = "invalid"
    with pytest.raises(ValueError, match="unavailable"):
        review.complete()
    review.state = "unavailable"
    reply = command(
        owner,
        dict(
            action="poll",
            owner=review.owner,
            handle=review.handle,
            login=review.login,
            digest=review.digest,
            show="1",
        ),
    )
    assert reply == dict(state="failed", position=(2, 3), reason="invalid")


class PhotoGrant(admission.Grant):
    def open(self, end, connected=None):
        from contextlib import nullcontext
        from io import BytesIO

        from urllib3 import HTTPResponse

        asset = api.Asset.read(row())

        def response(path, extra):
            if self.saved.fallback and "fullsize" in path:
                return nullcontext(SimpleNamespace(status_code=302))
            data = self.saved.photo.read_bytes()
            return nullcontext(
                SimpleNamespace(
                    status_code=200,
                    headers={"Content-Type": "image/png"},
                    raw=HTTPResponse(
                        body=BytesIO(data),
                        headers={"Content-Length": str(len(data))},
                        preload_content=False,
                    ),
                )
            )

        return SimpleNamespace(
            _response=response, member=lambda *a: asset, deadline=end
        ), asset


def test_playback_reports_actual_fallback_and_layout_scale(
    browser, tmp_path, monkeypatch
):
    from PIL import Image

    from postcardscene.display_planner import DisplayStep
    from postcardscene.playback_client import encode_layers
    from postcardscene.runtime.rich_canvas import RichCanvas, Target

    _, surfaces, _ = browser
    item = selection("album", album=ALBUM)
    owner, entry = active(item)
    entry.saved.config["originals"] = False
    entry.saved.photo = tmp_path / "image.png"
    step = DisplayStep(1, 1, 1, 0, "image", ((item.instance, row()["id"]),))
    grant = PhotoGrant(**vars(admission.pin(owner, 0, step.media[0])))
    monkeypatch.setattr(admission, "pin", lambda *a: grant)
    canvas = RichCanvas(surfaces)
    canvas.connections = owner

    def read():
        layer = dict(
            box=[0, 0, 10000, 10000],
            enabled=True,
            opacity=100,
            fit="contain",
            kind="image",
            assets=[],
        )
        return SimpleNamespace(scene=SimpleNamespace(widgets=(0,))), Target(
            [layer], {}, False, remote={0: step}
        )

    for fallback, side, quality in [
        (False, 2048, "fullsize"),
        (False, 32, "fullsize_upscaled"),
        (True, 32, "preview_upscaled"),
    ]:
        entry.saved.fallback = fallback
        Image.new("RGB", (side, side), "red").save(entry.saved.photo)
        shown = canvas.show_scene(
            step.surviving([step]), read, None, False, lambda: False, None
        )
        assert shown.content.layers == (("image", quality),)
        assert encode_layers(
            SimpleNamespace(layers=shown.content.layers, membership_id=1)
        )


def test_populated_weather_upgrade_rolls_back_after_column_add(tmp_path):
    import json

    from alembic import command
    from sqlalchemy.exc import IntegrityError
    from test_weather import CONFIG

    from postcardscene.persistence import Database
    from postcardscene.schema import migration_config, upgrade_database

    db = Database(tmp_path / "populated.sqlite3", create=True)
    with db.engine.begin() as conn:
        command.upgrade(migration_config(conn), "0021_weather")
        conn.exec_driver_sql(
            "INSERT INTO source(id,name,kind,configuration,enabled,instance) VALUES(1,'Forecast','weather',?,1,?)",
            (json.dumps(CONFIG), "a" * 64),
        )
        conn.exec_driver_sql(
            "INSERT INTO provider_connection(source_id,revision,approved,review) VALUES(1,?,'[]',0)",
            ("b" * 32,),
        )
        conn.exec_driver_sql("UPDATE utility_weather SET source_id=1, units='F'")
        conn.exec_driver_sql(
            "CREATE TRIGGER interrupt BEFORE UPDATE ON alembic_version BEGIN SELECT RAISE(ABORT,'interrupted'); END"
        )
    with pytest.raises(IntegrityError, match="interrupted"):
        upgrade_database(db.path)
    with db.engine.begin() as conn:
        assert (
            conn.exec_driver_sql("select version_num from alembic_version").scalar()
            == "0021_weather"
        )
        assert (
            "immich_account"
            not in conn.exec_driver_sql("select * from provider_connection").keys()
        )
        assert (
            conn.exec_driver_sql("select source_id from utility_weather").scalar() == 1
        )
        conn.exec_driver_sql("drop trigger interrupt")
    upgrade_database(db.path)
    with db.engine.connect() as conn:
        rows = conn.exec_driver_sql(
            "SELECT kind, instance, options FROM utility_component ORDER BY position"
        ).all()
        assert [r.kind for r in rows] == ["clock", "date", "weather"]
        assert rows[2].instance == "a" * 64
        assert json.loads(rows[2].options) == dict(
            units="F", place=True, icon=True, today=True, humidity=False
        )
        assert conn.exec_driver_sql(
            "select revision,immich_account from provider_connection"
        ).one() == ("b" * 32, None)
        assert (
            json.loads(
                conn.exec_driver_sql("select configuration from source").scalar()
            )
            == CONFIG
        )
    db.engine.dispose()
