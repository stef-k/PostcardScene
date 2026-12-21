"""Saved configuration and inactive Edit against real shared composition."""

import sqlite3
from contextlib import closing

import pytest
from sqlalchemy import select
from test_photo_drafts import LOCAL
from test_photo_drafts import book as book

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene.accounts import Administrator, revoke_sessions
from postcardscene.persistence import Database
from postcardscene.photo_drafts import Conflict, Drafts
from postcardscene.saved_configuration import saved_baseline
from postcardscene.settings import select_sequence, set_default_scene_dwell


@pytest.fixture
def shared(catalog):
    db, source, root, _ = catalog
    with db.transaction(write=True) as session:
        d.get_source(session, source).configuration = dict(
            path=str(root), recursive=False
        )
        widget = d.create_widget(
            session, name="Image", kind="image", configuration={}, source_id=source
        )
        scene = d.create_scene(
            session, name="Shared", layout="single", placements=[("main", widget.id)]
        )
        config = dict(name="Album", mode="ordered", memberships=[(scene.id, None)])
        target = d.create_sequence(session, **config).id
        return target, config, widget.id


def test_review_changes_and_independent_recovery(book, shared, catalog):
    db, source, root, policy = catalog
    target, config, widget = shared
    with db.transaction(write=True) as session:
        active = d.create_sequence(session, **config).id
        select_sequence(session, active)
        d.set_photo_picks(session, widget, ["b.jpg", "a.jpg"])
    saved, show = guided.saved_review(book, target)
    proof = guided.edit_proof(book, saved)
    for wrong in (show, guided.copy_proof(book, saved)):
        with pytest.raises(Conflict):
            guided.start_edit(book, target, wrong)
    first, second = [guided.start_edit(book, target, proof) for _ in range(2)]
    assert first.content == second.content and first.content.name == "Album"
    assert [g.picks for g in first.content.groups] == [("a.jpg", "b.jpg")]
    with db.transaction(write=True) as session:
        select_sequence(session, None)
        d.remove_sequence(session, active)
        assert d.create_sequence(session, **config).id == active
        select_sequence(session, active)
    with pytest.raises(Conflict):
        guided.start_edit(book, target, proof)
    for model, key in [
        (d.Scene, config["memberships"][0][0]),
        (d.Widget, widget),
        (d.Source, source),
        (d.Sequence, target),
    ]:
        current, _ = guided.saved_review(book, target)
        with db.transaction(write=True) as session:
            session.get(model, key).name += " changed"
        with pytest.raises(Conflict):
            guided.start_edit(book, target, guided.edit_proof(book, current))
    changed = book.remove(first.summary, 0)
    changed = book.add(changed.summary, LOCAL, str(root), picks=["c.jpg"])
    changed = book.change(changed.summary, seconds="17", fit="cover")
    changed = book.rename(changed.summary, "Renamed")
    with pytest.raises(Conflict):
        book.rename(first.summary, "Stale")
    revoke_sessions(db)
    with pytest.raises(Conflict):
        book.resume(first.summary.id)
    with db.transaction() as session:
        login = session.get(Administrator, 1).session_id
    fresh = Drafts(Database(db.path), policy, login)
    assert fresh.resume(first.summary.id) == changed
    assert changed.content.baseline == saved.baseline
    assert fresh.resume(second.summary.id) == second
    assert len(fresh.page()) == 2


def test_replaced_selected_and_missing(book, shared, catalog):
    db, source, root, _ = catalog
    target, config, widget = shared

    def proof():
        return guided.edit_proof(book, guided.saved_review(book, target)[0])

    def refused(token, identity=target):
        with pytest.raises(Conflict):
            guided.start_edit(book, identity, token)
        assert not book.page()

    original = proof()
    with db.transaction(write=True) as session:
        image = d.get_widget(session, widget)
        image.source_id = None
        session.flush()
        d.remove_source(session, source)
        replacement = d.create_source(
            session,
            name="Photos",
            kind=LOCAL,
            configuration=dict(recursive=False, path=str(root)),
        )
        assert replacement.id == source
        image.source_id = source
    refused(original)
    before = proof()
    with db.transaction(write=True) as session:
        d.remove_sequence(session, target)
    refused(before)
    with db.transaction(write=True) as session:
        assert d.create_sequence(session, **config).id == target
    refused(before)
    idle = proof()
    for identity in (str(target), True, False, 0, -1, 2**63, None, 1.0, "invalid", []):
        refused(idle, identity)
    with db.transaction(write=True) as session:
        select_sequence(session, target)
    refused(idle)
    selected = proof()
    refused(selected)
    refused(selected, str(target))


def test_canonical_stored_values_and_inheritance(shared, catalog):
    db, source, root, _ = catalog
    target, config, widget = shared

    def digest():
        with db.transaction() as session:
            return saved_baseline(session, target)[2]

    initial = digest()
    with db.transaction(write=True) as session:
        d.get_source(session, source).configuration = dict(
            recursive=False, path=str(root)
        )
    assert digest() == initial
    set_default_scene_dwell(db, 4321)
    seen = [initial, digest()]
    with db.transaction(write=True) as session:
        config["memberships"] *= 2
        d.update_sequence(session, target, enabled=True, **config)
    seen.append(digest())
    for picks in [[], ["b.jpg", "a.jpg"], ["a.jpg", "b.jpg"]]:
        with db.transaction(write=True) as session:
            d.set_photo_picks(session, widget, picks)
        seen.append(digest())
    assert seen.pop() == seen[-1]
    with db.transaction(write=True) as session:
        members = d.list_sequence_memberships(session, target)
        members[1].duration_override_seconds = 4321
    seen.append(digest())
    with db.transaction(write=True) as session:
        session.scalar(select(d.Scene)).duration_seconds = 4321
    seen.append(digest())
    set_default_scene_dwell(db, 4322)
    assert digest() == seen[-1]
    with db.transaction(write=True) as session:
        d.get_sequence(session, target).enabled = False
    seen.append(digest())
    with db.transaction(write=True) as session:
        d.get_widget(session, widget).configuration = {"advanced": True}
    seen.append(digest())
    assert len(set(seen)) == len(seen)


def test_stored_graph_fields_even_outside_guided_shape(shared, catalog):
    db, _, _, _ = catalog
    target, _, _ = shared
    with db.transaction(write=True) as session:
        baseline = saved_baseline(session, target)
        for model, changes in [
            (d.Sequence, dict(mode="shuffle")),
            (d.SequenceMembership, dict(position=5, id=77)),
            (d.Scene, dict(layout="other", enabled=False)),
            (d.ScenePlacement, dict(region="other", position=3, id=88)),
            (d.Widget, dict(kind="video", enabled=False)),
            (d.Source, dict(kind="mounted_directory", enabled=False, configuration={})),
        ]:
            row = session.scalar(select(model))
            for field, value in changes.items():
                with session.begin_nested() as change:
                    setattr(row, field, value)
                    session.flush()
                    assert saved_baseline(session, target) != baseline, (model, field)
                    change.rollback()
                assert saved_baseline(session, target) == baseline


@pytest.mark.parametrize(
    "damage",
    [
        "INSERT INTO sequence_membership(sequence_id, position, scene_id) SELECT id, 1, 999 FROM sequence",
        "UPDATE scene_placement SET widget_id=999",
        "UPDATE widget SET source_id=999",
    ],
)
def test_missing_dependency_refuses_baseline(shared, book, damage):
    db = book.database
    with db.transaction() as session:
        deletion = guided.review_deletion(book, session, shared[0])
    with closing(sqlite3.connect(db.path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute(damage)
    with db.transaction() as session, pytest.raises(d.DomainError):
        saved_baseline(session, shared[0])
    with pytest.raises(Conflict, match="incomplete"):
        guided.delete_saved(book, shared[0], deletion)


def test_dangling_selection_keeps_drafts_accessible(shared, sources_ui, catalog):
    _, client, db, _, _ = sources_ui
    with db.transaction() as session:
        login = session.get(Administrator, 1).session_id
    drafts = Drafts(db, catalog[3], login)
    target = shared[0]
    saved, _ = guided.saved_review(drafts, target)
    proof = guided.edit_proof(drafts, saved)
    deletion = guided.delete_proof(drafts, saved.baseline)
    draft = drafts.create()
    with closing(sqlite3.connect(db.path)) as connection, connection:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("UPDATE application_settings SET active_sequence_id=999")
    page = client.get("/presentations")
    assert page.status_code == 200 and draft.summary.id in page.text
    assert "Selected for the frame · Unavailable" in page.text
    assert "Current selection unavailable" in client.get("/settings").text
    assert 'name="original"' not in page.text
    with pytest.raises(Conflict):
        guided.saved_review(drafts, target)
    with pytest.raises(Conflict):
        guided.start_edit(drafts, target, proof)
    with pytest.raises(Conflict, match="Current selection unavailable"):
        guided.delete_saved(drafts, target, deletion)
    assert drafts.page() == (draft.summary,)


def test_mixed_dwell_inheritance(shared, catalog):
    db, source, _, _ = catalog
    target, config, _ = shared
    image = config["memberships"][0][0]
    with db.transaction(write=True) as session:
        video = d.create_widget(
            session, name="Video", kind="video", configuration={}, source_id=source
        )
        clip = d.create_scene(
            session, name="Clip", layout="single", placements=[("main", video.id)]
        )
        config["memberships"] = [(clip.id, None), (image, 10), (clip.id, 20)]
        d.update_sequence(session, target, enabled=True, **config)

    with db.transaction() as session:
        baseline = saved_baseline(session, target)
    set_default_scene_dwell(db, 45)
    with db.transaction(write=True) as session:
        assert saved_baseline(session, target) == baseline
        d.list_sequence_memberships(session, target)[1].duration_override_seconds = None
        session.flush()
        inherited = saved_baseline(session, target)
    set_default_scene_dwell(db, 60)
    with db.transaction() as session:
        assert saved_baseline(session, target) != inherited
