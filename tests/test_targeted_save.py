"""Guided editing alongside a selected presentation sharing the exact same Scene."""

import re
import sqlite3
from contextlib import closing, contextmanager

import pytest
from sqlalchemy import text
from test_display_planner import step
from test_guided_photos import direct, photo
from test_photo_drafts import book as book
from test_photo_setup import listener as listener
from test_presentations import convert, field
from test_saved_configuration import shared as shared

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene import photo_drafts
from postcardscene.display_planner import DisplayPlanner, PlanStatus
from postcardscene.photo_drafts import Conflict, StorageError
from postcardscene.photo_groups import Group, approved_folder, review_groups
from postcardscene.presentations import Choices, save_groups, save_inactive
from postcardscene.resource_health import evaluate_space
from postcardscene.settings import get_playback_settings, select_sequence


@pytest.fixture
def editing(book, catalog, shared, listener):
    db, _, root, _ = catalog
    target, config, widget = shared
    photo(root / "second.jpg")
    direct(catalog)
    with db.transaction(write=True) as session:
        d.set_photo_picks(session, widget, ["available.jpg", "second.jpg"])
        active, target = target, d.create_sequence(session, **config).id
        select_sequence(session, active)
    saved, _ = guided.saved_review(book, target)
    draft = guided.start_edit(book, target, guided.edit_proof(book, saved))
    return (
        book,
        saved,
        book.change(draft.summary, name="Winter", seconds="7", fit="cover"),
    )


@pytest.mark.parametrize("advanced", [True, False])
def test_shared_playback_and_activation_order(editing, advanced):
    book, saved, draft = editing
    db = book.database
    planner = DisplayPlanner(db)
    original, _ = guided.saved_review(book, saved.active)
    assert step(planner).media[0][1] == "available.jpg"
    _, show = guided.saved_review(book, saved.id)
    with db.transaction() as session:
        option = guided.selection_option(book, session, saved.id)
        idle = guided.selection_option(book, session, None)
    rival = guided.start_edit(book, saved.id, guided.edit_proof(book, saved))
    old = guided.preview(book, rival.summary)
    proof = guided.preview(book, draft.summary).proof
    assert guided.save(book, draft.summary, proof)[0] == saved.id
    with pytest.raises(Conflict):
        guided.save(book, draft.summary, proof)
    with pytest.raises(guided.TargetConflict):
        guided.save(book, rival.summary, old.proof)
    assert book.resume(rival.summary.id) == rival
    with pytest.raises(d.DomainError):
        guided.activate_option(book, option)
    with pytest.raises(Conflict):
        guided.show(book, saved.id, show)
    assert guided.saved_review(book, saved.active)[0] == original
    assert step(planner).media[0][1] == "second.jpg"
    current, fresh = guided.saved_review(book, saved.id)
    assert current.baseline[:2] == saved.baseline[:2]
    first = saved.groups[0].saved
    (group,) = current.groups
    assert group.saved.group == first.group
    assert (
        group.saved.scene_id != first.scene_id
        and group.saved.widget_id != first.widget_id
    )
    choices = group.saved.choices
    assert (choices.name, choices.fit, choices.dwell) == ("Winter", "cover", 7)
    if advanced:
        with db.transaction() as session:
            option = guided.selection_option(book, session, saved.id)
        guided.activate_option(book, option)
    else:
        guided.show(book, saved.id, fresh)
    with pytest.raises(Conflict):
        guided.activate_option(book, idle)
    assert step(planner).membership_id == group.saved.membership_id


@pytest.mark.parametrize("change", ["selected", "removed", "replaced", "dependency"])
def test_conflict_requires_new_copy_review(editing, shared, change):
    book, saved, draft = editing
    expected = draft.summary
    old = guided.preview(book, expected)
    _, show = guided.saved_review(book, saved.id)
    with book.database.transaction(write=True) as session:
        option = guided.selection_option(book, session, saved.id)
        if change == "selected":
            select_sequence(session, saved.id)
        elif change == "dependency":
            d.get_widget(session, shared[2]).name = "Changed"
        else:
            d.remove_sequence(session, saved.id)
            if change == "replaced":
                replacement = d.create_sequence(session, **shared[1])
                assert replacement.id == saved.id
    with pytest.raises(guided.TargetConflict):
        guided.save(book, expected, old.proof)
    with pytest.raises(d.DomainError):
        guided.activate_option(book, option)
    with pytest.raises(Conflict):
        guided.show(book, saved.id, show)
    review = guided.preview(book, expected)
    assert review.recovery and review.proof != old.proof
    with pytest.raises(Conflict):
        guided.save(book, expected, old.proof, as_copy=True)
    with pytest.raises(guided.TargetConflict):
        guided.save(book, expected, review.proof)
    assert book.resume(expected.id) == draft
    identity, _ = guided.save(book, expected, review.proof, as_copy=True)
    copy, _ = guided.saved_review(book, identity)
    assert copy.baseline[1] != saved.baseline[1] and not book.page()
    assert copy.groups[0].saved.choices.name == "Winter"
    with book.database.transaction() as session:
        target = session.get(d.Sequence, saved.id)
        if change != "removed":
            assert target.name == "Album" and identity != saved.id


def composition_rows(db):
    with db.transaction() as session:
        return [
            session.execute(model.__table__.select()).all()
            for model in (
                d.Source,
                d.Widget,
                d.WidgetPhoto,
                d.Scene,
                d.ScenePlacement,
                d.Sequence,
                d.SequenceMembership,
                photo_drafts.PhotoDraft,
            )
        ]


@pytest.mark.parametrize("as_copy", [True, False])
def test_unresolved_selection_blocks_insert(editing, monkeypatch, as_copy):
    book, saved, draft = editing
    db = book.database
    if as_copy:
        # Deliberate Idle makes the original edit eligible for copy recovery.
        with db.transaction(write=True) as session:
            select_sequence(session, None)
    else:
        folder = draft.content.groups[0].folder
        draft = book.add(book.create().summary, folder.kind, folder.path)
        draft = book.rename(draft.summary, "New")
    expected = draft.summary
    review = guided.preview(book, expected)
    assert review.recovery == as_copy
    before = composition_rows(db)
    writer = book.writer

    def before_writer(**options):
        with closing(sqlite3.connect(db.path)) as conn, conn:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute(
                "UPDATE application_settings SET active_sequence_id=?", (saved.id + 1,)
            )
        return writer(**options)

    with monkeypatch.context() as patch:
        patch.setattr(book, "writer", before_writer)
        with pytest.raises(d.DomainError, match="Repair the frame selection"):
            guided.save(book, expected, review.proof, as_copy=as_copy)
    with pytest.raises(d.DomainError, match="Repair the frame selection"):
        guided.preview(book, expected)
    assert composition_rows(db) == before
    assert book.resume(expected.id) == draft
    assert get_playback_settings(db).active_sequence_id == saved.id + 1
    assert DisplayPlanner(db).next().status == PlanStatus.INELIGIBLE
    with db.transaction(write=True) as session:
        select_sequence(session, None if as_copy else saved.active)
    fresh = guided.preview(book, expected)
    assert guided.save(book, expected, fresh.proof, as_copy=as_copy)[0] == saved.id + 1


def test_conversion_rollback(editing, monkeypatch):
    book, saved, draft = editing
    db = book.database
    folder = draft.content.groups[0].folder
    expected = book.add(
        draft.summary,
        folder.kind,
        folder.path,
        picks=[f"{i:04}-{'x' * 120}.jpg" for i in range(300)],
    ).summary
    proof = guided.preview(book, expected).proof

    before = composition_rows(db)

    def refused(message):
        with pytest.raises(StorageError, match=message):
            guided.save(book, expected, proof)
        assert composition_rows(db) == before

    with monkeypatch.context() as patch:
        patch.setattr(
            photo_drafts,
            "inspect_resource",
            lambda *_: evaluate_space("durable_state", 10 << 30, 0),
        )
        refused("space")
    with db.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TRIGGER interrupt BEFORE DELETE ON photo_draft BEGIN SELECT RAISE(ABORT,'interrupt'); END"
            )
        )
    refused("Write failed")
    with db.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER interrupt"))
    with db.transaction() as session:
        size = photo_drafts.database_bytes(session)
    with monkeypatch.context() as patch:
        patch.setitem(photo_drafts.MEMBER_LIMITS, photo_drafts.DB_NAME, size)
        refused("backup limit")
    assert guided.save(book, expected, proof)[0] == saved.id


@pytest.mark.parametrize("race", ["activate", "rename", "delete", "busy"])
def test_writer_after_live_review(editing, monkeypatch, race):
    book, saved, draft = editing
    expected = draft.summary
    review = guided.preview(book, expected)
    writer = book.writer

    def before_writer(**options):
        monkeypatch.setattr(book, "writer", writer)
        if race == "activate":
            guided.show(book, saved.id, guided.saved_review(book, saved.id)[1])
        elif race == "rename":
            book.rename(expected, "Later")
        elif race == "delete":
            book.delete(expected)
        else:
            return busy(**options)
        return writer(**options)

    @contextmanager
    def busy(**options):
        with book.database.transaction(write=True), writer(**options) as transaction:
            yield transaction

    monkeypatch.setattr(book, "writer", before_writer)
    failure = {"activate": guided.TargetConflict, "busy": StorageError}.get(
        race, Conflict
    )
    with pytest.raises(failure):
        guided.save(book, expected, review.proof)
    current, _ = guided.saved_review(book, saved.id)
    assert current.groups == saved.groups
    if race == "delete":
        assert not book.page()
    elif race == "rename":
        assert book.resume(expected.id).summary.name == "Later"
    else:
        assert book.resume(expected.id) == draft


def test_edit_and_copy_recovery_forms(shared, sources_ui, catalog, listener):
    _, client, db, _, _ = sources_ui
    direct(catalog)
    target = shared[0]
    page = client.get("/presentations")
    token = field(page, "csrf_token")

    def post(path, **values):
        return client.post(
            path, data=dict(csrf_token=token, **values), follow_redirects=True
        )

    def edit():
        response = post(
            "/presentations",
            action="edit",
            source=target,
            edit_proof=field(page, "edit_proof"),
        )
        assert "Edit saved presentation" in response.text
        return response.request.path, re.search(
            r'data-revision="(.*?)"', response.text
        )[1]

    editor, revision = edit()
    other, second = edit()
    old = re.search(rf'value="({target}\.[a-f0-9]+)"', client.get("/settings").text)[1]
    review = post(editor, action="preview", revision=revision)
    assert convert(post, editor, review).json["url"] == f"/presentations/{target}"
    stale = post("/settings/active-sequence", active_sequence_id=old)
    assert "selection changed" in stale.text
    recovery = post(other, action="preview", revision=second)
    assert recovery.json["recovery"] and "separate copy" in recovery.json["preview"]
    assert convert(post, other, recovery).status_code == 422
    response = post(
        other,
        action="save",
        intent="copy",
        revision=second,
        proof=recovery.json["proof"],
    )
    assert response.json["url"] != f"/presentations/{target}"
    with db.transaction() as session:
        assert len(d.list_sequences(session)) == 2


@pytest.mark.parametrize("grouped", [True, False])
@pytest.mark.parametrize("repair", [1, None])
def test_service_conversion_requires_resolved_selection(
    editing, catalog, grouped, repair
):
    db, source, root, policy = catalog
    _, saved, _ = editing
    assert (saved.active, saved.id) == (1, 2)
    names = ("available.jpg", "second.jpg")
    photos = [(root / name).read_bytes() for name in names]

    def convert_new():
        if grouped:
            with db.transaction() as session:
                folder = approved_folder(session, source, policy)
                selection = review_groups(session, [Group(folder, names)], policy)
            return save_groups(
                db, selection, policy, name="New", fit="cover", dwell=6, mode="ordered"
            )
        stat = (root / names[0]).stat()
        choices = Choices("New", str(root), False, "cover", 6, "ordered")
        return save_inactive(db, choices, (names[0], stat.st_size, stat.st_mtime_ns))

    with closing(sqlite3.connect(db.path)) as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("UPDATE application_settings SET active_sequence_id=3")
        conn.commit()
        planner = DisplayPlanner(db)
        assert planner.next().status == PlanStatus.INELIGIBLE
        before = list(conn.iterdump())
        with pytest.raises(d.DomainError):
            convert_new()
        assert list(conn.iterdump()) == before
        assert get_playback_settings(db).active_sequence_id == 3
        assert planner.next().status == PlanStatus.INELIGIBLE
    assert [(root / name).read_bytes() for name in names] == photos
    with db.transaction(write=True) as session:
        select_sequence(session, repair)
    assert convert_new() == 3
    assert get_playback_settings(db).active_sequence_id == repair
