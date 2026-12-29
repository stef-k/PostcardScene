import os
from dataclasses import replace

import pytest

from postcardscene.connections import records as r
from postcardscene.persistence import Database
from postcardscene.schema import upgrade_database

CONFIG = dict(
    version=1,
    auth="token",
    network="public",
    origin="https://git.example:443",
    project=7,
    minutes=15,
)


def test_sealing_ownership_rotation_and_restore(tmp_path, monkeypatch):
    key = os.urandom(32)
    monkeypatch.setattr(r.files, "key", lambda: key)
    db = Database(tmp_path / "db")
    upgrade_database(db.path)
    a = r.prepare(None, "First", True, CONFIG, b"synthetic-original")
    b = r.prepare(None, "Second", True, CONFIG, b"synthetic-other")
    with db.transaction(write=True) as session:
        r.save(session, None, a)
        r.save(session, None, b)
    assert b"synthetic-original" not in db.path.read_bytes()
    with db.transaction() as session:
        assert (
            r.current(session, a.instance, a.revision)[2].secret()
            == b"synthetic-original"
        )
    for wrong in (
        replace(b, envelope=a.envelope),
        replace(a, config=dict(CONFIG, project=8)),
    ):
        with pytest.raises(r.Fault, match="credential"):
            wrong.secret()
    new = r.prepare(a, "First", True, CONFIG, b"replacement")
    with db.transaction(write=True) as session:
        r.save(session, a, new)
    with (
        pytest.raises(r.Fault, match="conflict"),
        db.transaction(write=True) as session,
    ):
        r.save(session, a, new)
    with db.transaction(write=True) as session:
        assert (
            r.current(session, new.instance, new.revision)[2].secret() == b"replacement"
        )
        r.revoke(session, all_connections=True)
    with db.transaction() as session:
        source = session.get(r.domain.Source, 1)
        restored = r.snapshot(source, session.get(r.Binding, 1))
    assert (
        restored.review
        and restored.envelope == (None, None, None)
        and restored.revision != new.revision
    )
    with pytest.raises(r.Fault, match="review"):
        restored.authorize({})
    with pytest.raises(r.Fault, match="token"):
        r.prepare(restored, "First", True, CONFIG, b"", confirmed=True)
    assert (
        r.prepare(restored, "First", True, CONFIG, b"fresh", confirmed=True).secret()
        == b"fresh"
    )


def test_private_grants_reauthorize_only_exact_bindings(monkeypatch):
    key = os.urandom(32)
    monkeypatch.setattr(r.files, "key", lambda: key)
    config = dict(CONFIG, network="private")
    grants = {config["origin"]: ["10.1.1.1"]}
    monkeypatch.setattr(r.files, "available", lambda: grants)
    saved = r.prepare(None, "Private", True, config, b"original", confirmed=True)
    saved.authorize(grants)
    grants[config["origin"]] = ["10.1.1.2"]
    with pytest.raises(r.Fault, match="approval"):
        saved.authorize(grants)
    with pytest.raises(r.Fault, match="token"):
        r.prepare(saved, "Private", True, config, b"", confirmed=True)
    grants[config["origin"]] = ["10.1.1.1"]
    saved.authorize(grants)
    assert saved.secret() == b"original"
    key = os.urandom(32)
    with pytest.raises(r.Fault, match="credential"):
        saved.secret()
    assert (
        r.prepare(saved, "Private", True, config, b"replacement").secret()
        == b"replacement"
    )
