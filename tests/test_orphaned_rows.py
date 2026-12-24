"""Existing damage must never confer ownership on newly created objects."""

import sqlite3
from contextlib import closing
from threading import Event

import pytest
from sqlalchemy import select
from test_display_planner import step
from test_guided_photos import direct, photo
from test_photo_drafts import book as book
from test_photo_setup import listener as listener
from test_presentations import draft, field, save, show, start
from test_saved_configuration import shared as shared
from test_saved_deletion import state
from test_sequences_ui import choice, draft_fields, memberships
from test_sequences_ui import sequences_ui as sequences_ui

from postcardscene import catalog_reconciliation
from postcardscene import domain as d
from postcardscene.accounts import set_password
from postcardscene.catalog import MediaCatalogState, MediaItem
from postcardscene.catalog_requests import request_catalog_reconciliation
from postcardscene.display_planner import DisplayPlanner
from postcardscene.presentations import review_saved
from postcardscene.runtime import catalog_refresh
from postcardscene.settings import get_playback_settings, set_active_sequence


def damage(db, sql):
    with closing(sqlite3.connect(db.path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(sql)


MEMBERSHIP = (
    "INSERT INTO sequence_membership(sequence_id,scene_id,position) VALUES(2,1,1)"
)
PICK = "INSERT INTO widget_photo VALUES(2,'other.jpg')"


@pytest.mark.parametrize(
    ("sql", "picks"),
    [
        pytest.param(MEMBERSHIP, {}, id="membership"),
        pytest.param(
            "INSERT INTO scene_placement(scene_id,widget_id,position,region) VALUES(2,1,1,'extra')",
            {},
            id="placement",
        ),
        pytest.param(PICK, {}, id="whole"),
        pytest.param(PICK, {"pick": ["new.jpg"]}, id="explicit"),
        pytest.param(
            "UPDATE media_item SET source_id=2, seen_generation=1",
            {},
            id="first-generation",
        ),
        pytest.param(
            "UPDATE media_catalog_state SET source_id=2", {}, id="catalog-state"
        ),
    ],
)
def test_guided_creation(shared, sources_ui, catalog, listener, sql, picks):
    _, client, db, _, root = sources_ui
    direct(catalog)
    folder = root / "New"
    folder.mkdir()
    photo(folder / "new.jpg")
    originals = {p: p.read_bytes() for p in root.rglob("*.jpg")}
    token = field(client.get("/presentations"), "csrf_token")

    def post(url="/presentations", **data):
        return client.post(
            url, data=dict(csrf_token=token, **data), follow_redirects=True
        )

    start(post)
    set_active_sequence(db, shared[0])
    damage(db, sql)
    before = state(db)
    url = save(post, draft(folder, **picks))
    assert catalog_refresh.CatalogRefreshWorker(db, catalog[3], Event()).consume_one()
    with db.transaction() as session:
        sequence = int(url.split("/")[-1])
        (group,) = review_saved(session, sequence).groups
        source = group.saved.source_id
        assert session.get(MediaCatalogState, source).scan_generation == 1
        assert list(
            session.scalars(
                select(MediaItem.relative_path).where(MediaItem.source_id == source)
            )
        ) == ["new.jpg"]
        widget = d.list_widgets(session)[-1]
        assert d.photo_picks(session, widget) == (("new.jpg",) if picks else None)
        assert session.get(d.WidgetPhoto, (widget.id, "other.jpg")) is None
    assert before <= state(db)
    assert get_playback_settings(db).active_sequence_id == shared[0]
    show(client, post, url)
    assert step(DisplayPlanner(db)).media == ((source, "new.jpg"),)
    assert all(p.read_bytes() == data for p, data in originals.items())


def test_advanced_creation(sequences_ui):
    _, client, db, first, _, _, post = sequences_ui
    damage(db, MEMBERSHIP)
    before = state(db)
    path = "/sequences/new"
    page = client.get(path)
    data = dict(draft_fields(page), name="New")
    data["occurrences-0-scene_id"] = choice(page, first)
    assert "Sequence saved." in post(path, **data).text
    with db.transaction() as session:
        created = next(s.id for s in d.list_sequences(session) if s.name == "New")
    assert memberships(db, created) == [(first, 0, None)]
    assert before <= state(db)


@pytest.mark.parametrize("interrupted", [False, True])
def test_pending_orphan_does_not_block_refresh(catalog, interrupted):
    db, source, root, policy = catalog
    request_catalog_reconciliation(db, source)
    with db.transaction(write=True) as session:
        session.get(MediaCatalogState, source).scan_generation = int(interrupted)
        valid = d.create_source(
            session,
            name="Valid",
            kind="local_directory",
            configuration={"path": str(root), "recursive": False},
        ).id
    damage(db, "DELETE FROM source WHERE id=1")
    before = state(db)
    request_catalog_reconciliation(db, valid)
    worker = catalog_refresh.CatalogRefreshWorker(db, policy, Event())
    assert worker.consume_one()
    with db.transaction() as session:
        row = session.get(MediaCatalogState, valid)
        assert row.last_result == "ready" and not row.refresh_pending
    assert not worker.consume_one()
    assert before <= state(db)


def test_lost_owner_before_ack(catalog, monkeypatch):
    db, source, _, policy = catalog
    request_catalog_reconciliation(db, source)

    original = catalog_reconciliation.enumerate_local_directory

    def disappear(*args, **kwargs):
        damage(db, "DELETE FROM source WHERE id=1")
        yield from original(*args, **kwargs)

    monkeypatch.setattr(catalog_reconciliation, "enumerate_local_directory", disappear)
    assert catalog_refresh.CatalogRefreshWorker(db, policy, Event()).consume_one()
    with db.transaction() as session:
        row = session.get(MediaCatalogState, source)
        assert row.interrupted and row.refresh_pending


def test_bootstrap_refuses_surviving_draft(book, catalog):
    db = catalog[0]
    book.create()
    set_password(db, "owner", "reset test password")
    damage(db, "DELETE FROM administrator")
    before = state(db)
    with pytest.raises(ValueError, match="draft.*restore"):
        set_password(db, "replacement", "setup test password", initial=True)
    assert state(db) == before
