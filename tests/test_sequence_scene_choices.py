"""Scene choice continuity across competing configuration changes."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import event
from test_sequences_ui import choice, draft_fields, memberships
from test_sequences_ui import sequences_ui as sequences_ui

from postcardscene import domain as d
from postcardscene.settings import set_active_sequence


@pytest.mark.parametrize("race", [False, True])
def test_selected_candidate_replacement_requires_explicit_choice(sequences_ui, race):
    app, client, db, first, _, key, post = sequences_ui
    path = f"/sequences/{key}/edit"
    set_active_sequence(db, key)
    with db.transaction(write=True) as session:
        widget = d.list_scene_placements(session, first)[0].widget_id
        config = dict(layout="single", placements=[("main", widget)])
        d.create_scene(session, name="Third", **config)
        candidate = d.create_scene(session, name="First", **config).id
    assert candidate == 4
    before = memberships(db, key)
    page = client.get(path)
    data = draft_fields(page)
    field = "occurrences-0-scene_id"
    data[field] = choice(page, candidate)
    engine = app.extensions["postcardscene.database"].engine
    arrived = Event()

    def observe_writer(conn, cursor, statement, *args):
        if statement == "BEGIN IMMEDIATE":
            arrived.set()

    with ThreadPoolExecutor(1) as pool:
        with db.transaction(write=True) as session:
            d.remove_scene(session, candidate)
            if race:
                assert (
                    d.create_scene(session, name="Replacement", **config).id
                    == candidate
                )
                event.listen(engine, "before_cursor_execute", observe_writer)
                pending = pool.submit(post, path, **data)
                assert arrived.wait(3)
        if race:
            result = pending.result()
            event.remove(engine, "before_cursor_execute", observe_writer)
    if not race:
        failed = post(path, **data)
        assert "Invalid Scene" in failed.text
        data = draft_fields(failed)
        with db.transaction(write=True) as session:
            assert d.create_scene(session, name="Replacement", **config).id == candidate
        result = post(path, **data)
    assert memberships(db, key) == before
    assert "Invalid Scene" in result.text
    retry = draft_fields(result)
    assert retry["edit_proof"] == data["edit_proof"]
    for action in ("add", "down:0", "up:1", "remove:3", "save"):
        result = post(path, action=action, **retry)
        assert "Invalid Scene" in result.text
        retry = draft_fields(result)
    assert memberships(db, key) == before
    retry[field] = choice(result, candidate)
    assert "Sequence saved." in post(path, **retry).text


def test_new_sequence_rejects_changed_candidate(sequences_ui):
    _, client, db, first, _, _, post = sequences_ui
    path = "/sequences/new"
    page = client.get(path)
    data = dict(draft_fields(page), name="New")
    field = "occurrences-0-scene_id"
    data[field] = choice(page, first)
    with db.transaction(write=True) as session:
        d.get_scene(session, first).name = "Changed"
    rejected = post(path, **data)
    assert "Invalid Scene" in rejected.text
    with db.transaction(write=True) as session:
        d.get_scene(session, first).name = "First"
    restored = post(path, **draft_fields(rejected))
    assert "Invalid Scene" in restored.text
    assert choice(restored, first) == data[field]
    with db.transaction(write=True) as session:
        widget = d.create_widget(
            session,
            name="Other",
            kind="image",
            source_id=d.list_sources(session)[0].id,
            configuration={"fit": "cover"},
        )
        widget_id = widget.id
        d.list_scene_placements(session, first)[0].widget_id = widget_id
    changed = post(path, **data)
    assert "Invalid Scene" in changed.text
    data[field] = choice(changed, first)
    with db.transaction(write=True) as session:
        session.get(d.Widget, widget_id).configuration = {"fit": "contain"}
    assert "Invalid Scene" in post(path, **data).text
    with db.transaction() as session:
        assert len(d.list_sequences(session)) == 1


def test_long_selected_sequence_keeps_signed_choices_through_ordering(sequences_ui):
    _, client, db, first, second, key, post = sequences_ui
    with db.transaction(write=True) as session:
        d.update_sequence(
            session,
            key,
            name="Long",
            mode="ordered",
            enabled=True,
            memberships=[(first, None)] * 125,
        )
    set_active_sequence(db, key)
    path = f"/sequences/{key}/edit"
    page = client.get(path)
    data = draft_fields(page)
    data["name"] = "Renamed"
    proof = data["edit_proof"]
    for action in ("add", "up:125", "remove:125"):
        response = post(path, action=action, **data)
        assert response.status_code == 200
        data = draft_fields(response)
        assert data["edit_proof"] == proof
        if action == "add":
            data["occurrences-125-scene_id"] = choice(page, second)
    assert "Sequence saved." in post(path, action="save", **data).text
    assert memberships(db, key) == [(first, i, None) for i in range(124)] + [
        (second, 124, None)
    ]
