"""Direct Immich selection from native metadata observations."""

from uuid import UUID

import pytest

from postcardscene.immich.selection import Asset, Selection

OWNER, PARTNER, ALBUM, OTHER = [str(UUID(int=n)) for n in range(1, 5)]


def selection(mode, **values):
    return Selection.read(
        dict(version=1, instance="a" * 64, kind="IMAGE", mode=mode, values=values)
    )


def row(path="/Trips/Frame/a.jpg", n=5, **kwargs):
    return dict(
        dict(
            id=str(UUID(int=n)),
            ownerId=OWNER,
            libraryId=None,
            originalPath=path,
            type="IMAGE",
            isArchived=False,
            isOffline=False,
            isTrashed=False,
            visibility="timeline",
            updatedAt="2026-01-02T03:04:05Z",
            width=4000,
            height=3000,
            isEdited=False,
        ),
        **kwargs,
    )


def test_literal_named_directories_and_folder_scope():
    scope = dict(library=None, absolute=True, prefix=["Trips", "Frame"])
    named = selection("named", **scope, names=["Frame", "Frame", "%_é"])
    direct = selection("folder", **scope, recursive=False)
    nested = selection("folder", **scope, recursive=True)
    for path, expected in [
        ("/Trips/Frame/a.jpg", (False, True, True)),
        ("/Trips/Frame/May/Frame/Frame/a.jpg", (True, False, True)),
        ("/Trips/Frame/%_é/x", (True, False, True)),
        ("/Trips/Frame/May/Frame", (False, False, True)),
        ("/Trips/Frame/frame/c.jpg", (False, False, True)),
        ("/Trips/Frame2/Frame/a", (False, False, False)),
        ("Trips/Frame/Frame/a", (False, False, False)),
        ("/Trips/Frame/../Frame/a", (False, False, False)),
    ]:
        asset = Asset.read(row(path))
        assert (
            tuple(s.matches(asset, OWNER) for s in (named, direct, nested)) == expected
        )
    missing = row()
    del missing["libraryId"]
    assert not direct.matches(Asset.read(missing), OWNER)


def test_shared_pick_cannot_borrow_library_or_other_album_access():
    asset = Asset.read(row(ownerId=PARTNER))
    picks = selection(
        "individual",
        picks=[dict(asset=asset.id, album=a) for a in (ALBUM, OTHER, None)],
    )
    assert picks == selection(
        "individual", picks=[dict(asset=asset.id, album=ALBUM, label="Sunset.jpg")]
    )
    with pytest.raises(ValueError):
        selection("album", album=ALBUM, label="Bad\nname")
    assert picks.matches(asset, OWNER, ALBUM)
    assert not picks.matches(asset, OWNER, OTHER)
    assert not picks.matches(asset, OWNER)
    assert not selection(
        "individual", picks=[dict(asset=asset.id, album=None)]
    ).matches(asset, OWNER)
    for change in (
        dict(isTrashed=True),
        dict(isOffline=True),
        dict(visibility="archive"),
        dict(type="VIDEO"),
    ):
        assert not picks.matches(Asset.read(row(**change)), OWNER, ALBUM)
    with pytest.raises(ValueError):
        Asset.read(row(isTrashed=None))


def test_verify_before_key_and_enforce_original_permission(monkeypatch):
    from postcardscene.immich import api

    config = dict(
        origin="https://photos.example:443", account=OWNER, originals=True, browse=False
    )
    calls = []
    version = dict(major=3, minor=0, patch=1, prerelease=None)
    grants = ["asset.read", "asset.view", "user.read", "album.read"]

    def read(self, path):
        calls.append((path, "x-api-key" in self.headers))
        return {
            "server/version": version,
            "api-keys/me": dict(permissions=grants),
            "users/me": dict(id=OWNER),
        }[path]

    monkeypatch.setattr(api.Client, "_read", read)
    assert api.check(config, [], b"fixture", 10)["reason"] == "version"
    assert calls == [("server/version", False)]
    version.update(major=4)
    assert api.check(config, [], b"fixture", 10)["reason"] == "permissions"
    grants.append("asset.download")
    assert api.check(config, [], b"fixture", 10)["account"] == OWNER
    assert calls[-3:] == [
        ("server/version", False),
        ("api-keys/me", True),
        ("users/me", True),
    ]
    config["account"] = PARTNER
    assert api.check(config, [], b"fixture", 10)["reason"] == "account"


def test_connection_save_sleep_and_offline_removal(sources_ui, monkeypatch):
    import os
    import re
    import threading
    from types import SimpleNamespace

    from sqlalchemy import select

    from postcardscene.connections import ipc, records
    from postcardscene.runtime.connections import Connections
    from postcardscene.runtime.schedule import ScheduleWorker

    app, client, db, _, _ = sources_ui
    base = "http://127.0.0.1:8080"
    route = "/sources/connections"
    cookie = app.config["SESSION_COOKIE_NAME"]
    client.set_cookie(cookie, client.get_cookie(cookie).value, domain="127.0.0.1")
    page = client.get(route + "/immich", base_url=base)
    assert "A crop cannot be relied on" in page.text
    data = dict(
        csrf_token=re.search(r'name="csrf_token"[^>]*value="([^"]+)"', page.text)[1],
        name="Frame",
        network="public",
        origin="https://photos.example",
        minutes="15",
        provider="immich",
        enabled="y",
        token="synthetic-marker",
    )
    key = os.urandom(32)
    monkeypatch.setattr(records.files, "key", lambda: key)
    stop = threading.Event()
    schedule = ScheduleWorker(db, None, stop)
    schedule._publish(state="ready", desired_active=True, applied_active=True)
    runtime = Connections(db, stop, schedule)
    runtime.grants = {}
    monkeypatch.setattr(
        ipc, "call", lambda op, token=b"", **fields: runtime.command(op, fields, token)
    )
    monkeypatch.setattr(runtime, "launch", lambda *args: None)

    def post(op, **extra):
        response = client.post(
            route,
            base_url=base,
            headers={"Origin": base},
            data=dict(data, op=op, **extra),
        )
        assert "synthetic-marker" not in response.text
        return response.json

    def verify():
        handle = post("save")["handle"]
        runtime.publish(
            "", SimpleNamespace(result=dict(reason="ok", account=OWNER, excess=False))
        )
        return handle

    first = verify()
    schedule._publish(desired_active=False)
    stopped = post("poll", handle=first)
    assert stopped["error"] == "sleep"
    assert "Asleep · retry after wake" in stopped["message"]
    schedule._publish(desired_active=True)
    assert post("poll", handle=first)["error"] == "expired"
    with db.transaction() as session:
        assert not session.scalar(select(records.Binding))
    handle = verify()
    assert "location" in post("poll", handle=handle)
    assert post("poll", handle=handle)["error"] == "expired"

    def saved():
        with db.transaction() as session:
            b = session.scalar(select(records.Binding))
            return records.snapshot(session.get(records.domain.Source, b.source_id), b)

    old = saved()
    assert old.config["account"] == OWNER and old.secret() == b"synthetic-marker"
    assert b"synthetic-marker" not in db.path.read_bytes()
    data.update(instance=old.instance, revision=old.revision, token="")
    runtime.stop_event.set()
    assert "location" in post("withdraw", confirm="Frame")
    new = saved()
    assert not new.enabled and new.review and new.envelope == (None, None, None)
    assert new.instance == old.instance and new.revision != old.revision


def test_full_index_sparse_match_capacity_and_expiry():
    from postcardscene.immich.index import Pages
    from postcardscene.immich.refresh import Membership

    pages = Pages()
    budget = pages.free
    owner = Membership(pages)
    scope = dict(library=None, absolute=True, prefix=["Trips"])
    all_items = selection("folder", **scope, recursive=True)
    sparse = selection("named", **scope, names=["Last"])
    (walk,) = owner.start([all_items, sparse], OWNER, 300, 0)
    for i in range(1000):
        walk.request(i)
        items = [row(n=n) for n in range(100000 - i * 100, 99900 - i * 100, -1)]
        walk.accept(dict(assets=dict(items=items, nextCursor=str(i))), i)
    assert not owner.current
    walk.request(1000)
    walk.accept(dict(assets=dict(items=[], nextCursor=None)), 1000)
    index = owner.current[all_items].index
    assert index.count == 100000
    assert index.choose(fraction=0)[0] == OWNER
    assert index.choose(fraction=0.999999)[0] == str(UUID(int=100000))
    assert index.choose(after=OWNER)[0] == PARTNER
    assert index.choose(fraction=0, recent=(OWNER, PARTNER))[0] == ALBUM
    (refresh,) = owner.start([all_items, sparse], OWNER, 300, 1001)
    for i in range(1000):
        refresh.request(1001 + i / 10)
        items = [row(n=n) for n in range(100 * i + 1, 100 * i + 101)]
        refresh.accept(dict(assets=dict(items=items, nextCursor=str(i))), 1001 + i / 10)
    refresh.request(1101)
    refresh.accept(
        dict(assets=dict(items=[row("/Trips/Last/a", 100001)], nextCursor=None)), 1101
    )
    assert refresh.failed == {all_items: "capacity"}
    assert owner.current[all_items].index is index
    assert owner.current[sparse].index.choose()[0] == str(UUID(int=100001))
    owner.expire(1900)
    assert list(owner.current) == [sparse]
    owner.cancel()
    assert pages.free == budget


def test_cursor_replay_discards_partial_and_exact_order():
    import json

    from postcardscene.immich.index import Pages
    from postcardscene.immich.refresh import Membership

    owner = Membership(Pages())
    rule = selection("album", album=ALBUM)
    (walk,) = owner.start([rule], OWNER, 300, 0)
    for n in range(2):
        payload = json.loads(walk.request(n))
        assert payload["filter"] == dict(albumIds=dict(any=[ALBUM]))
        assert payload.get("cursor") == ("opaque" if n else None)
        walk.accept(dict(assets=dict(items=[row()], nextCursor="opaque")), n)
    assert walk.failed == {rule: "invalid"} and not owner.current
    exact = selection(
        "individual", picks=[dict(asset=a, album=ALBUM) for a in (OTHER, PARTNER)]
    )
    (walk,) = owner.start([exact], OWNER, 300, 2)
    for asset in (OTHER, PARTNER):
        query = json.loads(walk.request(3))
        assert query["filter"] == {"albumIds": {"any": [ALBUM]}, "id": {"eq": asset}}
        walk.accept(dict(assets=dict(items=[row(id=asset)], nextCursor=None)), 3)
    index = owner.current[exact].index
    assert index.choose()[0] == OTHER
    assert index.choose(after=OTHER)[0] == PARTNER
    assert index.choose(after=PARTNER, wrap=False) is None
    owner.cancel()


def test_video_rejects_changed_length_and_truncated_body():
    from contextlib import contextmanager
    from io import BytesIO
    from types import SimpleNamespace

    from urllib3.response import HTTPResponse

    from postcardscene.immich.api import Denied
    from postcardscene.immich.media import Video

    video = Video(500, "video/mp4", '"fixed"', None)
    response = SimpleNamespace(
        status_code=206,
        headers={
            "Content-Type": video.mime,
            "Content-Range": "bytes 1-3/500",
            "Content-Length": "3",
            "ETag": video.etag,
        },
        raw=HTTPResponse(body=BytesIO(b"ab"), preload_content=False),
    )

    @contextmanager
    def read(path, extra):
        assert extra["Range"] == "bytes=1-3" and extra["If-Range"] == video.etag
        yield response

    client = SimpleNamespace(_response=read)
    asset = Asset.read(row(type="VIDEO"))
    stream = video.stream(client, asset, 1, 3)
    assert next(stream) == b"ab"
    with pytest.raises(Denied) as error:
        next(stream)
    assert error.value.result["reason"] == "interrupted"
    response.headers["Content-Range"] = "bytes 1-3/501"
    with pytest.raises(Denied):
        next(video.stream(client, asset, 1, 3))
    response.status_code = 200
    with pytest.raises(Denied):
        Video.inspect(response, 1, 3)


@pytest.mark.parametrize(
    "edited,expected",
    [
        (True, "thumbnail?size=preview&edited=true"),
        (False, "original"),
        (None, "thumbnail?size=preview&edited=true"),
    ],
)
def test_fullsize_redirect_never_follows_location_or_downloads_edits(edited, expected):
    import time
    from contextlib import contextmanager
    from io import BytesIO
    from types import SimpleNamespace

    from PIL import Image
    from urllib3.response import HTTPResponse

    from postcardscene.immich.media import photo

    buf = BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (30, 20)).save(buf, "JPEG", exif=exif)
    headers = {"Content-Type": "image/jpeg", "Content-Length": str(buf.tell())}
    calls = []

    @contextmanager
    def read(path, extra):
        calls.append(path)
        if len(calls) == 1:
            yield SimpleNamespace(
                status_code=302, headers={"Location": "https://other.invalid"}
            )
        else:
            yield SimpleNamespace(
                status_code=200,
                headers=headers,
                raw=HTTPResponse(
                    body=BytesIO(buf.getvalue()), headers=headers, preload_content=False
                ),
            )

    asset = Asset.read(row(isEdited=edited))
    result = photo(
        SimpleNamespace(_response=read, deadline=time.monotonic() + 3), asset, True
    )
    base = "assets/" + asset.id + "/"
    assert calls == [
        base + "thumbnail?size=fullsize" + ("" if edited is False else "&edited=true"),
        base + expected,
    ]
    assert (result.width, result.height) == (20, 30)
    assert result.data == buf.getvalue()
    assert result.rendition == ("original" if edited is False else "preview")
    assert result.reduced == (edited is not False)


def prepare_immich(monkeypatch):
    import os

    from postcardscene.connections import records

    key = os.urandom(32)
    monkeypatch.setattr(records.files, "key", lambda: key)
    config = dict(
        kind="immich",
        account=OWNER,
        network="public",
        auth="token",
        minutes=15,
        version=1,
        origin="https://photos.example:443",
        originals=False,
    )
    return records.prepare(None, "Photos", True, config, b"fixture")


def test_scoped_widget_round_trip_and_stale_review(catalog, monkeypatch):
    from postcardscene import rich_drafts as drafts
    from postcardscene import rich_scenes as rich
    from postcardscene.connections import records

    db, *_ = catalog
    saved = prepare_immich(monkeypatch)
    scene = drafts.blank()
    choice = dict(
        version=1,
        instance=saved.instance,
        kind="IMAGE",
        mode="album",
        values=dict(album=ALBUM, label="Summer trips"),
    )
    scene["layers"][0].update(
        fit="contain",
        widget=dict(
            name="Photos",
            kind="image",
            configuration=dict(immich=choice),
            picks=None,
            source=saved.instance + saved.revision,
        ),
    )
    with db.transaction(write=True) as session:
        records.save(session, None, saved)
        row = rich.insert_scene(session, scene, rich.resolve_sources(session, [scene]))
    with db.transaction(write=True) as session:
        assert rich.read_scene(session, rich.d.get_scene(session, row))[0] == scene
        records.save(
            session, saved, records.prepare(saved, "Renamed", True, saved.config, b"")
        )
    with db.transaction() as session, pytest.raises(ValueError):
        rich.resolve_sources(session, [scene])
    choice["version"] = 2
    with pytest.raises(ValueError):
        rich.validate_scene(scene)


def test_saved_turns_verify_before_search_and_suspend_denied_album():
    from types import SimpleNamespace

    from postcardscene.immich.index import Pages
    from postcardscene.immich.schedule import Schedule

    a, b = (selection("album", album=k) for k in (ALBUM, OTHER))
    saved = SimpleNamespace(config=dict(account=OWNER, minutes=5))
    schedule = Schedule(saved, (a, b), Pages(), 0)
    for t in (0, 1):
        assert schedule.turn(t)["browse"] is False
        schedule.complete(dict(reason="ok", account=OWNER), t + 1, 0)
    for t, key in [(2, ALBUM), (3, OTHER)]:
        assert schedule.turn(t)["continuation"]["filter"]["albumIds"]["any"] == [key]
        schedule.complete(
            dict(
                reason="ok",
                assets=dict(items=[row()], nextCursor="next" if key == ALBUM else None),
            ),
            t + 1,
            0,
        )
    assert schedule.turn(4)["continuation"]["cursor"] == "next"
    schedule.complete(dict(reason="query"), 5, 0)
    assert schedule.choose(a, 6) is None
    assert schedule.choose(b, 6).identity == (b.instance, row()["id"])
    states = schedule.status(6)["selections"]
    assert [s["matches"] for s in states] == [None, 1]
    assert states[0]["reason"] == "query"
    assert schedule.due == 304
    schedule.discard()


def test_scene_admits_strip_and_charges_verified_pixels_in_paint_order(monkeypatch):
    from types import SimpleNamespace

    from postcardscene.immich import admission

    class Transfer:
        def __init__(self, grant, end, verify=False, capacity=0):
            self.grant = grant
            self.pipe = None
            assert capacity >= 100

        def result(self, deadline, owner=None):
            return (
                self.grant,
                4000,
                4000 if self.grant.identity == 1 else 500,
                "image/jpeg",
                "fullsize",
                100,
            )

        def close(self):
            pass

    monkeypatch.setattr(admission, "Transfer", Transfer)
    monkeypatch.setattr(
        admission,
        "pin",
        lambda owner, widget, identity: SimpleNamespace(identity=identity),
    )
    local = dict(path="local", width=4000, height=3000)
    target = SimpleNamespace(
        remote={0: SimpleNamespace(kind="photo_strip", widget_id=1, media=[1, 2, 3])},
        layers=[
            dict(kind="photo_strip", assets=[]),
            dict(kind="image", assets=[local]),
        ],
        assets={"local": None},
    )
    plan = admission.Admission(None, None)
    plan.apply(target, None)
    assert [a.identity for a, _ in target.assets.values()] == [1, 2, 3]
    assert not target.layers[1]["assets"] and plan.remaining == 4000000
    plan.close()


def test_conflicting_nonmatch_on_later_page_keeps_authorized_generation():
    from postcardscene.immich.index import Pages
    from postcardscene.immich.refresh import Membership

    item = selection(
        "folder", library=None, absolute=True, prefix=["Trips"], recursive=True
    )
    owner = Membership(Pages())
    (initial,) = owner.start([item], OWNER, 300, 0)
    initial.accept(dict(assets=dict(items=[row()], nextCursor=None)), 1)
    prior = owner.current[item]
    free = owner.pages.free
    (walk,) = owner.start([item], OWNER, 300, 2)
    for path, cursor in [("/Trips/a", "a"), ("/Trips/a", "b"), ("/Other/a", None)]:
        walk.request(3)
        walk.accept(dict(assets=dict(items=[row(path)], nextCursor=cursor)), 4)
    assert walk.failed == {item: "invalid"}
    assert owner.current[item] is prior and owner.pages.free == free


def test_entire_album_index_is_reachable_in_bounded_pages():
    from postcardscene.immich.discovery import Browse

    browse = Browse(None, None, 0, "albums", None)
    rows = [dict(name=f"A{i:04}", id=str(UUID(int=i))) for i in range(1, 4097)]
    page = browse.receive(dict(items=rows, cursor=None))
    seen = []
    while True:
        assert 0 < len(page["items"]) <= 24 and not page["limited"]
        assert page["page"] == len(seen) // 24 + 1
        seen.extend(page["items"])
        if not page["more"]:
            break
        page = browse.move("next")
    assert seen == rows
    previous = browse.move("back")
    assert previous["page"] == 170 and previous["items"] == rows[4056:4080]


def test_cursor_navigation_commits_only_live_successes(catalog, monkeypatch):
    from threading import Event

    from postcardscene.connections import records
    from postcardscene.runtime.connections import Connections

    saved = prepare_immich(monkeypatch)
    with catalog[0].transaction(write=True) as db:
        records.save(db, None, saved)
    runtime = Connections(catalog[0], Event())
    runtime.grants = {}
    queries = []
    runtime.launch = lambda key, source, config, *args: queries.append(
        config["discovery"]
    )
    fields = dict(
        owner="login",
        instance=saved.instance,
        revision=saved.revision,
        view="assets",
        album=ALBUM,
        session="",
    )

    def move(direction):
        reply = runtime.command("browse", fields | dict(direction=direction), b"")
        if "handle" in reply:
            return dict(owner="login", handle=reply["handle"])
        fields.update(session=reply["session"])
        return reply

    def finish(handle, **result):
        runtime.test["result"] = dict(reason="ok") | result
        reply = runtime.poll("poll", handle)
        if "session" in reply:
            fields.update(session=reply["session"])
        return reply

    rows = [dict(name=str(n)) for n in range(1, 101)]
    finish(move("start"), items=rows, cursor="second")
    expiry = runtime.browse.expires
    for page in range(2, 6):
        assert move("next")["page"] == page
    confirmed = runtime.browse
    for reason in ("server", "network"):
        assert finish(move("next"), reason=reason)["retry"]
        assert runtime.browse is confirmed and confirmed.query["cursor"] is None
        assert confirmed.start == 96 and len(confirmed.history) == 4
    cancelled = move("next")
    with pytest.raises(records.Fault, match="expired"):
        runtime.poll("cancel", cancelled)
    retry = move("retry-next")
    with pytest.raises(records.Fault, match="expired"):
        runtime.poll("poll", cancelled)
    assert finish(retry, items=[dict(name="101")], cursor=None)["page"] == 6
    assert [q["cursor"] for q in queries] == [None] + ["second"] * 4
    fields["session"] = confirmed.token  # The successful poll response was lost.
    with pytest.raises(records.Fault, match="expired"):
        move("next")
    assert (
        finish(move("retry-next"), items=[dict(name="101")], cursor=None)["page"] == 6
    )
    assert runtime.browse.expires == expiry
    assert finish(move("back"), reason="timeout")["retry"]
    assert finish(move("back"), items=rows, cursor="second")["items"] == rows[96:]
    assert finish(move("next"), reason="auth")["reason"] == "auth"
    assert runtime.browse is None
    finish(move("start"), items=rows[:1], cursor="second")
    late = move("next")
    runtime.browse.expires = 0
    with pytest.raises(records.Fault, match="expired"):
        finish(late, items=[], cursor=None)
    with pytest.raises(records.Fault, match="expired"):
        move("next")
