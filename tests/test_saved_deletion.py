"""Reviewed deletion over real SQLite writers and authenticated control forms."""

import sqlite3
from contextlib import closing, contextmanager

import pytest
from sqlalchemy.exc import OperationalError
from test_display_planner import step
from test_guided_photos import direct, photo
from test_photo_drafts import book as book
from test_photo_setup import listener as listener
from test_presentations import field
from test_saved_configuration import shared as shared
from test_targeted_save import editing as editing

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene.accounts import revoke_sessions
from postcardscene.display_planner import DisplayPlanner
from postcardscene.photo_drafts import Conflict
from postcardscene.settings import select_sequence


def state(db):
    with closing(sqlite3.connect(db.path)) as conn:
        return set(conn.iterdump())


@contextmanager
def refused(db, error=Conflict, match=None):
    before = state(db)
    with pytest.raises(error, match=match):
        yield
    assert state(db) == before


@pytest.mark.parametrize("advanced", [False, True])
def test_shared_playback_and_retry(shared, sources_ui, catalog, advanced):
    _, client, db, _, root = sources_ui
    active, config, widget = shared
    photo(root / "second.jpg")
    direct(catalog)
    photos = {path: path.read_bytes() for path in root.iterdir()}
    with db.transaction(write=True) as session:
        d.set_photo_picks(session, widget, ["available.jpg", "second.jpg"])
        target = d.create_sequence(session, **config).id
        select_sequence(session, active)
    planner = DisplayPlanner(db)
    assert step(planner).media[0][1] == "available.jpg"
    page = client.get("/presentations")
    csrf = field(page, "csrf_token")
    for action in ("create", "edit"):
        assert (
            client.post(
                "/presentations",
                data=dict(
                    csrf_token=csrf,
                    action=action,
                    source=target,
                    edit_proof=field(page, "edit_proof"),
                ),
            ).status_code
            == 302
        )
    paths = [f"/presentations/{target}", f"/sequences/{target}"]
    forms = [page, client.get(paths[1] + "/edit")]

    def remove(index):
        return client.post(
            paths[index] + "/delete",
            data=dict(
                csrf_token=csrf, delete_proof=field(forms[index], "delete_proof")
            ),
        )

    before = state(db)
    assert remove(advanced).status_code == 302
    after = state(db)
    assert not after - before
    removed = before - after
    assert len(removed) == 2
    assert any(
        line.startswith(f'INSERT INTO "sequence" VALUES({target},') for line in removed
    )
    assert any(line.startswith('INSERT INTO "sequence_membership"') for line in removed)
    for index in (not advanced, advanced):
        response = remove(index)
        assert response.status_code == 409 and "no longer exists" in response.text
        assert ("choose Edit" if index else "Return to Presentations") in response.text
        assert "delete_proof" not in response.text
        assert state(db) == after
    assert step(planner).media[0][1] == "second.jpg"
    assert all(path.read_bytes() == data for path, data in photos.items())


@pytest.mark.parametrize("first", ["guided", "advanced", "save", "delete"])
def test_writer_order(editing, first):
    book, saved, draft = editing
    db, target = book.database, saved.id
    proof = guided.delete_proof(book, saved.baseline)
    _, show = guided.saved_review(book, target)
    with db.transaction() as session:
        option = guided.selection_option(book, session, target)
    preview = guided.preview(book, draft.summary)
    if first == "delete":
        guided.delete_saved(book, target, proof)
        with refused(db):
            guided.show(book, target, show)
        with refused(db, d.DomainError):
            guided.activate_option(book, option)
        with refused(db, guided.TargetConflict):
            guided.save(book, draft.summary, preview.proof)
        assert book.resume(draft.summary.id) == draft
        assert guided.preview(book, draft.summary).recovery
        return
    if first == "save":
        guided.save(book, draft.summary, preview.proof)
    elif first == "guided":
        guided.show(book, target, show)
    else:
        guided.activate_option(book, option)
    with refused(db, Conflict if first == "save" else guided.Selected):
        guided.delete_saved(book, target, proof)


def test_changes_before_and_after_removal(book, shared):
    db = book.database
    target, config, widget = shared
    with db.transaction(write=True) as session:
        # Keep the preceding ID occupied for both same-ID replacements.
        d.create_sequence(session, **config)
        active = d.create_sequence(session, **config).id
        select_sequence(session, active)

    def replace_selected(session):
        select_sequence(session, None)
        d.remove_sequence(session, active)
        assert d.create_sequence(session, **config).id == active
        select_sequence(session, active)

    def review():
        with db.transaction() as session:
            return guided.review_deletion(book, session, target)

    for model, key in [(d.Sequence, target), (d.Widget, widget), (d.Sequence, active)]:
        proof = review()
        with db.transaction(write=True) as session:
            if model is d.Sequence and key == active:
                replace_selected(session)
            else:
                session.get(model, key).name += " changed"
        with refused(db):
            guided.delete_saved(book, target, proof)
    guided.delete_saved(book, target, review())
    with db.transaction(write=True) as session:
        with pytest.raises(d.DomainError):
            d.update_sequence(session, target, **config, enabled=True)
        d.get_widget(session, widget).name = "Later"
        replace_selected(session)


def test_invalid_revoked_and_interrupted(book, shared, monkeypatch):
    db, target = book.database, shared[0]
    saved, show = guided.saved_review(book, target)
    proof = guided.delete_proof(book, saved.baseline)
    for wrong in (None, "ø" * 64, show, guided.edit_proof(book, saved)):
        with refused(db):
            guided.delete_saved(book, target, wrong)
    with db.transaction(write=True), refused(db, OperationalError, "locked"):
        guided.delete_saved(book, target, proof)
    remove = d.remove_sequence

    def interrupt(session, identity):
        remove(session, identity)
        assert session.get(d.Sequence, identity) is None
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(d, "remove_sequence", interrupt)
        with refused(db, RuntimeError, "interrupted"):
            guided.delete_saved(book, target, proof)
    guided.delete_saved(book, target, proof)
    with db.transaction(write=True) as session:
        assert d.create_sequence(session, **shared[1]).id == target
    with refused(db):
        guided.delete_saved(book, target, proof)
    with db.transaction() as session:
        fresh = guided.review_deletion(book, session, target)
    revoke_sessions(db)
    with refused(db, match="Sign in"):
        guided.delete_saved(book, target, fresh)


def test_unavailable_mount_and_new_login(shared, sources_ui):
    _, client, db, source, root = sources_ui
    target = shared[0]
    with db.transaction(write=True) as session:
        row = d.get_source(session, source)
        row.kind = "mounted_directory"
        row.configuration = dict(path=str(root / "offline"), recursive=False)
    path = f"/sequences/{target}"
    old = client.get(path + "/edit")
    token = field(old, "delete_proof")
    client.post("/logout", data=dict(csrf_token=field(old, "csrf_token")))
    client.post(
        "/login",
        data=dict(
            username="admin",
            password="sources test password",
            csrf_token=field(client.get("/login"), "csrf_token"),
        ),
    )
    page = client.get(path + "/edit")

    def delete(proof):
        return client.post(
            path + "/delete",
            data=dict(csrf_token=field(page, "csrf_token"), delete_proof=proof),
        )

    before = state(db)
    assert "confirm again" in delete(token).text
    assert state(db) == before
    token = field(page, "delete_proof")
    with db.transaction(write=True) as session:
        select_sequence(session, target)
    before = state(db)
    assert "cannot be deleted" in delete(token).text
    assert state(db) == before
    with db.transaction(write=True) as session:
        select_sequence(session, None)
    # Returning to the reviewed state is sufficient. No live mount needed.
    assert delete(token).status_code == 302
