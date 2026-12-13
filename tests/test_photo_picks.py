"""Exact photo identity across authority edits, restart and restored catalogs."""

import os
from datetime import datetime, timezone
from importlib.metadata import version

import pytest
from PIL import Image
from test_backup import progress
from test_backup import source_db as source_db

from postcardscene import domain as d
from postcardscene.backup import archive, capture, restore
from postcardscene.backup.files import DB_NAME
from postcardscene.catalog import invalidate_catalog
from postcardscene.catalog_reconciliation import reconcile_filesystem_source
from postcardscene.filesystem_source import PathPolicy
from postcardscene.image_selection import list_selected_images
from postcardscene.persistence import Database
from postcardscene.photo_picks import MAX_MEMBERS


def test_photo_authority_cannot_be_reassigned(catalog):
    db, source_id, root, _ = catalog
    with db.transaction(write=True) as session:
        fields = dict(name="Photos", kind="image", configuration={}, enabled=True)
        widget = d.create_widget(session, **fields, source_id=source_id)
        for invalid in (
            ["../x.jpg"],
            ["a/b.jpg"],
            ["clip.mp4"],
            ["x.jpg"] * 2,
            [f"{i}.jpg" for i in range(MAX_MEMBERS + 1)],
        ):
            with pytest.raises(d.DomainError):
                d.set_photo_picks(session, widget.id, invalid)
            assert d.photo_picks(session, widget) is None
        d.set_photo_picks(session, widget.id, ["x.jpg"])
        changed = dict(
            name="Other",
            kind="local_directory",
            enabled=True,
            configuration={"path": str(root / "other"), "recursive": True},
        )
        other = d.create_source(session, **changed)
        with pytest.raises(d.PhotoAuthorityError):
            d.update_source(session, source_id, **changed)
        with pytest.raises(d.PhotoAuthorityError):
            d.update_widget(session, widget.id, **fields, source_id=other.id)
        assert widget.source_id == source_id
        assert d.get_source(session, source_id).configuration["path"] == str(root)
        assert d.photo_picks(session, widget) == ("x.jpg",)


def restore_snapshot(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    capture.snapshot(scratch / DB_NAME, os.getuid(), os.getuid(), os.getgid(), progress)
    (scratch / "config.py").write_text('TRUSTED_HOSTS = ["localhost"]')
    (scratch / "session.key").write_bytes(bytes(32))
    path = archive.build(
        scratch, datetime.now(timezone.utc), version("postcardscene"), progress
    )
    restored = tmp_path / "restored"
    restored.mkdir()
    with path.open("rb") as stream:
        digest = archive.digest(stream, progress)
    verified = archive.verify_local(path, digest, restored, progress)
    restore.validate_semantics(restored, verified)
    db = Database(restored / DB_NAME)
    with db.transaction(write=True) as session:
        invalidate_catalog(session)
    return db


def test_picks_survive_restart_absence_and_restore(source_db, tmp_path):
    from postcardscene.accounts import Administrator

    root = tmp_path / "photos"
    root.mkdir()
    for name in ("before.png", "chosen.png", "next.png"):
        Image.new("RGB", (20, 10)).save(root / name)
    db = Database(source_db)
    with db.transaction(write=True) as session:
        session.add(
            Administrator(
                username="admin", password_hash="fixture", session_id="fixture"
            )
        )
        source = d.create_source(
            session,
            name="Folder",
            kind="local_directory",
            configuration={"path": str(root), "recursive": False},
        )
        source_id = source.id
        widget = d.create_widget(
            session, name="Exact", kind="image", configuration={}, source_id=source_id
        )
        widget_id = widget.id
        d.set_photo_picks(session, widget_id, ["chosen.png"])

    def selected(database):
        reconcile_filesystem_source(database, source_id, PathPolicy([root]))
        with database.transaction() as session:
            items, _ = list_selected_images(session, widget_id)
            return [item.relative_path for item in items]

    assert selected(db) == ["chosen.png"]
    db.engine.dispose()
    restarted = Database(source_db)
    renamed = (root / "chosen.png").rename(root / "renamed.png")
    assert selected(restarted) == []
    restarted.engine.dispose()
    restored = restore_snapshot(tmp_path)
    assert selected(restored) == []
    renamed.rename(root / "chosen.png")
    assert selected(restored) == ["chosen.png"]
    restored.engine.dispose()


def test_mounted_capacity_and_retargeting(catalog):
    db, _, root, _ = catalog
    names = tuple(f"{i:04}.png" for i in range(MAX_MEMBERS))
    with db.transaction(write=True) as session:
        config = dict(path=str(root), recursive=False)
        source = d.create_source(
            session, name="NAS", kind="mounted_directory", configuration=config
        )
        widget = d.create_widget(
            session, name="Exact", kind="image", configuration={}, source_id=source.id
        )
        d.set_photo_picks(session, widget.id, names)
        with pytest.raises(d.DomainError, match=str(MAX_MEMBERS)):
            d.set_photo_picks(session, widget.id, (*names, "extra.png"))
        with pytest.raises(d.PhotoAuthorityError):
            d.update_source(
                session,
                source.id,
                name="NAS",
                kind="local_directory",
                configuration=config,
                enabled=True,
            )
        assert d.photo_picks(session, widget) == names
