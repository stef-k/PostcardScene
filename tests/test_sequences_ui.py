"""Sequence configuration HTTP behavior over real login, CSRF and SQLite."""

import html
import re
import sqlite3
from contextlib import closing
from importlib import import_module

import pytest
from test_guided_photos import direct
from test_presentations import field

from postcardscene import domain as d
from postcardscene.display_planner import DisplayPlanner, PlanStatus
from postcardscene.settings import get_playback_settings, set_active_sequence


@pytest.fixture
def sequences_ui(sources_ui):
    app, client, db, source_id, _ = sources_ui
    with db.transaction() as session:
        widget = d.create_widget(
            session,
            name="Photo",
            kind="image",
            source_id=source_id,
            configuration={"fit": "contain"},
        )
        first = d.create_scene(
            session, name="First", layout="single", placements=[("main", widget.id)]
        ).id
        second = d.create_scene(
            session,
            name="Second disabled",
            layout="single",
            placements=[("main", widget.id)],
            enabled=False,
        ).id
        sequence = d.create_sequence(
            session,
            name="Original",
            mode="ordered",
            memberships=[(first, None), (second, 1), (first, 86400)],
        ).id
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', client.get("/settings").text
    )[1]

    def post(path, **data):
        selected = data.get("active_sequence_id")
        if isinstance(selected, int):
            data["active_sequence_id"] = re.search(
                rf'value="({selected}\.[a-f0-9]+)"', client.get("/settings").text
            )[1]
        return client.post(
            path, data={"csrf_token": token, **data}, follow_redirects=True
        )

    return app, client, db, first, second, sequence, post


def draft_fields(response):
    """Submit the rendered draft as a browser would, including selected options."""
    markup = re.search(
        r'<form method="post" class="card mb-4"[^>]*>(.*?)</form>', response.text, re.S
    )[1]
    data = {}
    for tag in re.findall(r"<input\b[^>]*>", markup):
        if 'type="checkbox"' in tag and "checked" not in tag:
            continue
        name = re.search(r'name="([^"]+)"', tag)[1]
        value = re.search(r'value="([^"]*)"', tag)
        data[name] = html.unescape(value[1]) if value else "y"
    for name, options in re.findall(
        r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', markup, re.S
    ):
        selected = next(
            (tag for tag in re.findall(r"<option[^>]*>", options) if "selected" in tag),
            re.search(r"<option[^>]*>", options)[0],
        )
        data[name] = html.unescape(re.search(r'value="([^"]*)"', selected)[1])
    return data


def choice(page, key):
    return re.search(
        rf'<option[^>]*value="({key}\.[a-f0-9]+)">Scene {key} ·', page.text
    )[1]


def memberships(db, sequence):
    with db.transaction() as session:
        return [
            (row.scene_id, row.position, row.duration_override_seconds)
            for row in d.list_sequence_memberships(session, sequence)
        ]


def test_complete_ordered_shuffle_draft_and_repeated_occurrences(
    sequences_ui, monkeypatch
):
    _, client, db, first, second, sequence, post = sequences_ui

    def forbidden(*args, **kwargs):
        pytest.fail("Configuration request started runtime or external work")

    monkeypatch.setattr("subprocess.Popen", forbidden)
    monkeypatch.setattr("socket.socket.connect", forbidden)
    monkeypatch.setattr("socket.getaddrinfo", forbidden)
    monkeypatch.setattr("threading.Thread.start", forbidden)
    path = f"/sequences/{sequence}/edit"
    page = client.get(path)
    data = draft_fields(page)
    assert data["occurrences-2-scene_id"] == choice(page, first)
    before = memberships(db, sequence)
    for action in ("up:2", "down:0", "remove:2", "add"):
        data = draft_fields(post(path, **{**data, "action": action}))
        assert memberships(db, sequence) == before
    data.update(
        {
            "name": "Changed",
            "mode": "shuffle",
            "occurrences-2-scene_id": choice(page, second),
            "occurrences-2-duration_override_seconds": "1",
        }
    )
    assert "Sequence saved." in post(path, **data).text
    assert memberships(db, sequence) == [
        (first, 0, 86400),
        (first, 1, None),
        (second, 2, 1),
    ]
    with db.transaction() as session:
        rows = d.list_sequence_memberships(session, sequence)
        assert len({row.id for row in rows}) == 3
        assert d.get_sequence(session, sequence).mode == "shuffle"
        assert not d.get_scene(session, second).enabled
    data = draft_fields(client.get(path))
    data.update(name="New ordered", mode="ordered")
    data.pop("enabled")
    assert "Sequence saved." in post("/sequences/new", **data).text
    with db.transaction() as session:
        new = d.list_sequences(session)[-1]
        assert new.mode == "ordered" and not new.enabled
    for route in ("/sequences", path):
        text = client.get(route).text
        assert "Second disabled" in text and "Disabled" in text
        assert str(db.path) not in text
    assert (
        "Active selection saved."
        in post("/settings/active-sequence", active_sequence_id=sequence).text
    )
    assert (
        "Fallback dwell saved."
        in post("/settings/default-dwell", default_scene_dwell_seconds=45).text
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("duration_override_seconds", "0"),
        ("duration_override_seconds", "86401"),
        ("duration_override_seconds", "1.5"),
        ("duration_override_seconds", "invalid"),
        ("scene_id", "99999"),
        ("scene_id", "invalid"),
        ("scene_id", "0"),
        ("scene_id", "01"),
    ],
)
def test_invalid_occurrence_preserves_complete_configuration(
    sequences_ui, field, value
):
    _, client, db, _, _, sequence, post = sequences_ui
    path = f"/sequences/{sequence}/edit"
    data = draft_fields(client.get(path))
    before = memberships(db, sequence)
    data.update({"name": "Must not save", f"occurrences-1-{field}": value})
    response = post(path, **data)
    assert 'aria-invalid="true"' in response.text
    invalid = f"occurrences-1-{field}"
    assert re.search(rf'<[^>]*autofocus[^>]*id="{invalid}"', response.text)
    assert f'aria-describedby="{invalid}-error"' in response.text
    returned = draft_fields(response)
    returned.pop("csrf_token")
    data.pop("csrf_token")
    assert returned == data
    assert memberships(db, sequence) == before
    with db.transaction() as session:
        assert d.get_sequence(session, sequence).name == "Original"


def test_split_occurrences_are_visible_preserved_and_explicitly_replaced(sequences_ui):
    _, client, db, first, second, sequence, post = sequences_ui
    with db.transaction() as session:
        widget = d.create_widget(
            session,
            name="Other",
            kind="image",
            source_id=d.list_sources(session)[0].id,
            configuration={"fit": "cover"},
        )
        split = d.create_scene(
            session,
            name="Future split",
            layout="split_vertical",
            placements=[("left", widget.id), ("right", d.list_widgets(session)[0].id)],
        ).id
        d.update_sequence(
            session,
            sequence,
            name="Split list",
            mode="ordered",
            enabled=True,
            memberships=[(split, 10), (first, None), (split, 20)],
        )
    path = f"/sequences/{sequence}/edit"
    before = memberships(db, sequence)
    assert client.get("/sequences").text.count("Not executable in V0") == 2
    data = draft_fields(client.get(path))
    assert (
        data["occurrences-0-scene_id"] == data["occurrences-2-scene_id"] == str(split)
    )
    response = post(path, **{**data, "name": "Changed"})
    assert "replace or remove unsupported split occurrences" in response.text
    assert memberships(db, sequence) == before
    data = draft_fields(post(path, **{**data, "action": "up:2"}))
    assert data["occurrences-1-scene_id"] == str(split)
    assert memberships(db, sequence) == before
    data = draft_fields(post(path, **{**data, "action": "remove:0"}))
    data["occurrences-0-scene_id"] = choice(response, second)
    assert "Sequence saved." in post(path, **data).text
    assert memberships(db, sequence) == [(second, 0, 20), (first, 1, None)]
    data["occurrences-0-scene_id"] = str(split)
    assert 'aria-invalid="true"' in post("/sequences/new", **data).text
    with db.transaction() as session:
        assert d.get_scene(session, split).layout == "split_vertical"
        assert len(d.list_sequences(session)) == 1


def test_empty_draft_rejected_and_invalid_input_survives_moves(sequences_ui):
    _, client, db, _, _, sequence, post = sequences_ui
    path = f"/sequences/{sequence}/edit"
    before = memberships(db, sequence)
    data = draft_fields(client.get(path))
    data["occurrences-0-duration_override_seconds"] = "bad value"
    data = draft_fields(post(path, **{**data, "action": "down:0"}))
    assert data["occurrences-1-duration_override_seconds"] == "bad value"
    for _ in range(3):
        data = draft_fields(post(path, **{**data, "action": "remove:0"}))
    assert "Supply at least one single Scene" in post(path, **data).text
    assert memberships(db, sequence) == before


def test_active_idle_disabled_dwell_validation_and_delete_lifecycle(sequences_ui):
    _, client, db, _, _, sequence, post = sequences_ui
    assert get_playback_settings(db).default_scene_dwell_seconds == 30
    before = memberships(db, sequence)
    path = f"/sequences/{sequence}/edit"
    data = draft_fields(client.get(path))
    data.pop("enabled")
    assert "Sequence saved." in post(path, **data).text
    assert memberships(db, sequence) == before
    with db.transaction() as session:
        assert not d.get_sequence(session, sequence).enabled
    assert "Original — Disabled" in client.get("/settings").text
    proof = field(client.get(path), "delete_proof")
    for selected in (sequence, 0, sequence):
        assert (
            "Active selection saved."
            in post("/settings/active-sequence", active_sequence_id=selected).text
        )
        assert get_playback_settings(db).active_sequence_id == (selected or None)
    for invalid in ("9999", "bad", "-1", str(2**100), ""):
        assert (
            'aria-invalid="true"'
            in post("/settings/active-sequence", active_sequence_id=invalid).text
        )
        assert get_playback_settings(db).active_sequence_id == sequence
    for dwell in (1, 86400):
        assert (
            "Fallback dwell saved."
            in post("/settings/default-dwell", default_scene_dwell_seconds=dwell).text
        )
        assert get_playback_settings(db).default_scene_dwell_seconds == dwell
    for invalid in ("0", "86401", "1.5", "bad", ""):
        assert (
            'aria-invalid="true"'
            in post("/settings/default-dwell", default_scene_dwell_seconds=invalid).text
        )
        assert get_playback_settings(db).default_scene_dwell_seconds == 86400
    delete = f"/sequences/{sequence}/delete"
    assert 'name="delete_proof"' not in client.get(path).text
    response = post(delete, delete_proof=proof)
    assert "Pause and Sleep do not deselect" in response.text
    assert get_playback_settings(db).active_sequence_id == sequence
    post("/settings/active-sequence", active_sequence_id=0)
    assert "Nothing was deleted" in post(delete).text
    response = post(delete, delete_proof=field(client.get(path), "delete_proof"))
    assert "Saved presentation deleted." in response.text
    assert get_playback_settings(db).active_sequence_id is None
    with db.transaction() as session:
        assert session.get(d.Sequence, sequence) is None
        assert session.query(d.SequenceMembership).count() == 0
        assert len(d.list_scenes(session)) == 2
        assert len(d.list_widgets(session)) == len(d.list_sources(session)) == 1


def test_authentication_csrf_and_missing_resources(sequences_ui):
    app, client, db, _, _, sequence, _ = sequences_ui
    anonymous = app.test_client()
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', anonymous.get("/login").text
    )[1]
    pages = ["/sequences", "/sequences/new", f"/sequences/{sequence}/edit"]
    mutations = [
        *pages[1:],
        f"/sequences/{sequence}/delete",
        f"/presentations/{sequence}/delete",
        "/settings/active-sequence",
        "/settings/default-dwell",
    ]
    for path in pages:
        assert anonymous.get(path).location.startswith("/login")
    for path in mutations:
        assert anonymous.post(
            path, data={"csrf_token": token, "action": "add"}
        ).location.startswith("/login")
        for bad_token in (None, "bad"):
            assert (
                client.post(
                    path, data={"csrf_token": bad_token, "action": "add"}
                ).status_code
                == 400
            )
    assert client.get(f"/sequences/{sequence}/delete").status_code == 405
    assert client.get("/sequences/99999/edit").status_code == 404
    with db.transaction() as session:
        assert len(d.list_sequences(session)) == 1


def test_creation_cannot_resolve_missing_selection(sequences_ui, catalog):
    _, client, db, first, _, active, post = sequences_ui
    direct(catalog)
    path = "/sequences/new"
    data = draft_fields(client.get(path))
    data.pop("csrf_token")
    data.update(
        {
            "name": "B",
            "mode": "shuffle",
            "occurrences-0-scene_id": choice(client.get(path), first),
            "occurrences-0-duration_override_seconds": "17",
        }
    )
    assert "Sequence saved." in post(path, **data).text
    set_active_sequence(db, active)
    planner = DisplayPlanner(db)
    assert planner.next().status == PlanStatus.READY
    data["name"] = "New album"
    with closing(sqlite3.connect(db.path)) as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("UPDATE application_settings SET active_sequence_id=3")
        conn.commit()
        assert planner.next().status == PlanStatus.INELIGIBLE
        before = list(conn.iterdump())
        response = post(path, **data)
        assert "Current selection unavailable" in response.text
        assert "Sequence saved." not in response.text
        assert "Supply at least one" not in response.text
        recovered = draft_fields(response)
        recovered.pop("csrf_token")
        assert recovered == data
        assert list(conn.iterdump()) == before
        assert get_playback_settings(db).active_sequence_id == 3
        assert planner.next().status == PlanStatus.INELIGIBLE

    for repair in (active, None):
        set_active_sequence(db, repair)
        assert "Sequence saved." in post(path, **data).text
        assert get_playback_settings(db).active_sequence_id == repair


@pytest.mark.parametrize("replace", [False, True])
def test_review_survives_conflict_and_redisplay(sequences_ui, replace):
    _, client, db, first, _, key, post = sequences_ui
    path = f"/sequences/{key}/edit"
    stale = draft_fields(client.get(path))
    stale.pop("csrf_token")  # The fixture posts valid CSRF independently.
    stale["name"] = "My unsaved changes"
    if replace:
        with db.transaction(write=True) as session:
            instance = d.get_sequence(session, key).instance
            d.remove_sequence(session, key)
            successor = d.create_sequence(
                session, name="Successor", mode="ordered", memberships=[(first, 12)]
            )
            assert successor.id == key and successor.instance != instance
        set_active_sequence(db, key)
    else:
        other = draft_fields(client.get(path))
        other["occurrences-1-duration_override_seconds"] = "12"
        assert "Sequence saved." in post(path, **other).text

    with closing(sqlite3.connect(db.path)) as conn:
        before = list(conn.iterdump())
        for action in ("save", "add", "up:3", "down:2", "remove:3", "save"):
            response = post(path, action=action, **stale)
            assert "Sequence saved." not in response.text
            assert "Reopen" in response.text
            assert "This presentation is selected" not in response.text
            assert 'name="delete_proof"' not in response.text
            assert list(conn.iterdump()) == before
            returned = draft_fields(response)
            returned.pop("csrf_token")
            if action == "save":
                assert returned == stale
            stale = returned
    current = draft_fields(client.get(path))
    current["name"] = "Reviewed"
    assert "Sequence saved." in post(path, **current).text
    assert get_playback_settings(db).active_sequence_id == (key if replace else None)


def test_edit_requires_its_own_current_login_review(sequences_ui):
    _, client, db, _, _, key, post = sequences_ui
    path = f"/sequences/{key}/edit"
    page = client.get(path)
    data = draft_fields(page)
    data["name"] = "Unsaved"
    original = data.pop("edit_proof")
    selection = re.search(rf'value="{key}\.([a-f0-9]+)"', client.get("/settings").text)[
        1
    ]
    for proof in (None, "invalid", field(page, "delete_proof"), selection):
        if proof:
            data["edit_proof"] = proof
        invalid = post(path, **dict(data, name=""))
        assert 'aria-invalid="true"' in invalid.text
        retry = dict(draft_fields(invalid), name="Unsaved")
        assert "Reopen Sequences" in post(path, **retry).text

    client.post("/logout", data={"csrf_token": data["csrf_token"]})
    client.post(
        "/login",
        data=dict(
            username="admin",
            password="sources test password",
            csrf_token=field(client.get("/login"), "csrf_token"),
        ),
    )
    current = draft_fields(client.get(path))
    data.update(edit_proof=original, csrf_token=current["csrf_token"])
    assert "Reopen Sequences" in post(path, **data).text
    with db.transaction() as session:
        assert d.get_sequence(session, key).name == "Original"
    assert "Sequence saved." in post(path, **dict(current, name="Reviewed")).text


def test_duplicate_originals_survive_empty_save_and_retry(sequences_ui):
    _, client, db, first, _, _, post = sequences_ui
    config = dict(name="Album", mode="ordered", memberships=[(first, None)])
    with db.transaction(write=True) as session:
        keys = [d.create_sequence(session, **config).id for _ in range(2)]
    references = set()
    retries = []
    for key in keys:
        path = f"/sequences/{key}/edit"
        page = client.get(path)
        label = re.search(r"Album · [A-F0-9-]+", page.text)[0]
        references.add(label)
        data = draft_fields(page)
        removed = post(path, **dict(data, action="remove:0", name="Unsaved"))
        assert label in removed.text
        failed = post(path, **draft_fields(removed))
        assert "Supply at least one single Scene" in failed.text
        assert label in failed.text
        added = post(path, action="add", **draft_fields(failed))
        retry = draft_fields(added)
        assert retry["name"] == "Unsaved" and retry["edit_proof"] == data["edit_proof"]
        retry["occurrences-0-scene_id"] = choice(added, first)
        retries.append((path, retry))
    assert len(references) == 2
    (path, corrected), (stale_path, stale) = retries
    assert "Sequence saved." in post(path, **corrected).text
    with db.transaction(write=True) as session:
        d.remove_sequence(session, keys[-1])
        assert d.create_sequence(session, **config).id == keys[-1]
    refused = post(stale_path, **stale)
    assert "Reopen Sequences" in refused.text
    assert "Stored original" not in refused.text
    assert draft_fields(refused)["edit_proof"] == stale["edit_proof"]


def test_selected_recovery_never_promotes_invalid_choices(sequences_ui, monkeypatch):
    _, client, db, first, _, key, post = sequences_ui
    path = f"/sequences/{key}/edit"
    with db.transaction(write=True) as session:
        widget = d.list_scene_placements(session, first)[0].widget_id
        twin = d.create_scene(
            session, name="First", layout="single", placements=[("main", widget)]
        ).id
    set_active_sequence(db, key)
    page = client.get(path)
    for identity in (first, twin):
        label = f"Scene {identity} · First"
        assert label in page.text and label in client.get("/scenes").text
    assert f"Scene {first} · First" in client.get("/sequences").text
    assert "This presentation is selected" in page.text
    data = draft_fields(page)
    data.update(name="Unsaved", mode='"><invalid>')
    del data["occurrences-0-scene_id"]
    data["occurrences-1-scene_id"] = "1.0"
    data["occurrences-1-duration_override_seconds"] = "broken"
    monkeypatch.setattr(
        import_module("postcardscene.web.sequences"),
        "save_sequence",
        lambda *_: pytest.fail("Invalid selections reached the writer"),
    )
    for action in ("save", "up:1", "save"):
        response = post(path, **data, action=action)
        assert "<invalid>" not in response.text
        assert "Deletion requires a fresh review" in response.text
        assert "Saving this selected Sequence" in response.text
        assert 'name="delete_proof"' not in response.text
        returned = draft_fields(response)
        assert returned["mode"] == data["mode"]
        assert returned["edit_proof"] == data["edit_proof"]
        data = returned
        if action == "save":
            assert response.text.count('aria-invalid="true"') == 4
    assert returned["occurrences-0-scene_id"] == "1.0"
    assert returned["occurrences-0-duration_override_seconds"] == "broken"
    assert returned["occurrences-1-scene_id"] == ""


def test_selected_rollback_preserves_review(sequences_ui):
    _, client, db, _, _, key, post = sequences_ui
    path = f"/sequences/{key}/edit"
    set_active_sequence(db, key)
    data = dict(draft_fields(client.get(path)), name="Unsaved")
    before = memberships(db, key)
    with closing(sqlite3.connect(db.path)) as conn:
        conn.execute(
            "CREATE TRIGGER stop BEFORE INSERT ON sequence_membership "
            "BEGIN SELECT RAISE(ABORT, 'interrupted'); END"
        )
        failed = post(path, **data)
        assert "Save failed" in failed.text and "running show" in failed.text
        returned = draft_fields(failed)
        returned.pop("csrf_token")
        data.pop("csrf_token")
        assert returned == data
        assert memberships(db, key) == before
        conn.execute("DROP TRIGGER stop")
    assert "Sequence saved." in post(path, **draft_fields(failed)).text
    data = draft_fields(client.get(path))
    set_active_sequence(db, None)
    stale = post(path, **data)
    assert "Reopen Sequences" in stale.text
    assert "running show" not in stale.text
