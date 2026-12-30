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
    runtime = Connections(db, threading.Event())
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
    runtime.stop_event.set()
    assert post("poll", handle=first)["error"] == "expired"
    runtime.stop_event.clear()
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
