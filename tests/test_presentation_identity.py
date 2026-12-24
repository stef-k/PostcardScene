"""Authenticated identification independent of names, position and edit authority."""

import re
import sqlite3
from contextlib import closing
from html import unescape

import pytest
from test_display_planner import step
from test_guided_photos import direct
from test_presentations import field
from test_saved_configuration import shared as shared
from test_saved_deletion import state

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene.display_planner import DisplayPlanner
from postcardscene.draft_snapshot import MAX_BYTES, Content, compact, encode
from postcardscene.draft_store import PhotoDraft
from postcardscene.photo_drafts import PAGE_SIZE
from postcardscene.presentations import Choices, save_inactive
from postcardscene.saved_configuration import saved_baseline
from postcardscene.settings import select_sequence


def test_identical_presentations_and_drafts(shared, sources_ui, monkeypatch):
    _, client, db, _, _ = sources_ui
    active, config, _ = shared
    tokens = iter(["1234abcd" + c * 56 for c in "ab"])
    with db.transaction(write=True) as session, monkeypatch.context() as patch:
        patch.setattr(d.secrets, "token_hex", lambda _: next(tokens))
        first, second = [d.create_sequence(session, **config).id for _ in range(2)]
        select_sequence(session, active)
    page = client.get("/presentations")
    labels = re.findall('aria-label="Review ([^"]+)"', page.text)
    assert len(set(labels)) == 3
    for target, label in zip((first, second), labels[1:], strict=True):
        reference = label.split(" · ")[1]
        for path in (
            "/settings",
            "/sequences",
            f"/sequences/{target}/edit",
            f"/presentations/{target}",
        ):
            assert reference in client.get(path).text
        for action in ("Edit", "Edit a copy of", "Delete presentation"):
            assert f'aria-label="{action} {label}"' in page.text
    for _ in range(2):
        response = client.post(
            "/presentations",
            data=dict(
                action="edit",
                source=first,
                csrf_token=field(page, "csrf_token"),
                edit_proof=field(page, "edit_proof"),
            ),
        )
        assert response.status_code == 302
    with db.transaction(write=True) as session:
        d.get_sequence(session, first).name = "July"
    manager = client.get("/presentations").text
    assert (
        len(set(re.findall('aria-label="Resume Album · Draft ([^"]+)"', manager))) == 2
    )
    assert manager.count("July · " + labels[1].split(" · ")[1]) >= 3
    assert manager.count("Original or frame selection changed") == 2
    assert "Preview to check your options" in client.get(response.location).text
    with db.transaction(write=True) as session:
        select_sequence(session, first)
    assert client.get("/presentations").text.count("is selected. Preview") == 2
    assert "Preview to save a separate copy" in client.get(response.location).text
    with db.transaction(write=True) as session:
        select_sequence(session, None)
        d.remove_sequence(session, second)
        d.remove_sequence(session, first)
    assert "Preview to save a separate copy" in client.get(response.location).text
    assert (
        client.get("/presentations").text.count("Original may no longer be available.")
        == 2
    )
    with db.transaction(write=True) as session:
        assert d.create_sequence(session, **config).id == first
    assert (
        client.get("/presentations").text.count("Original may no longer be available.")
        == 2
    )


@pytest.mark.parametrize("change", ["rename", "selection", "replacement"])
def test_activation_snapshot(shared, sources_ui, catalog, monkeypatch, change):
    _, client, db, _, _ = sources_ui
    direct(catalog)
    incoming, config, _ = shared
    with db.transaction(write=True) as session:
        outgoing = d.create_sequence(session, **dict(config, name="Old")).id
        select_sequence(session, outgoing)

    review = guided.review_in_session

    def concurrent(*args):
        result = review(*args)
        with db.transaction(write=True) as session:
            if change == "rename":
                d.get_sequence(session, incoming).name = "New"
                d.get_sequence(session, outgoing).name = "Renamed"
            else:
                select_sequence(session, None)
                if change == "replacement":
                    d.remove_sequence(session, outgoing)
                    assert (
                        d.create_sequence(
                            session, **dict(config, name="Replacement")
                        ).id
                        == outgoing
                    )
                    select_sequence(session, outgoing)
        return result

    path = f"/presentations/{incoming}"
    with monkeypatch.context() as patch:
        patch.setattr(guided, "review_in_session", concurrent)
        page = client.get(path)
    assert "selects Album · " in page.text and "replaces Old · " in page.text
    refused = client.post(
        path,
        data=dict(csrf_token=field(page, "csrf_token"), confirm=field(page, "confirm")),
    )
    assert "Review it again before confirming" in refused.text


@pytest.mark.parametrize(
    "damage", ["binary title", "long title", "version", "baseline"]
)
def test_unreadable_metadata_is_local(sources_ui, damage):
    _, client, db, _, _ = sources_ui
    valid = encode(Content("Album", "3"))
    name, payload = {
        "binary title": (b"Album", valid),
        "long title": ("x" * 129, valid),
        "version": ("Album", valid.replace(b"[1,", b"[2,")),
        "baseline": ("Album", valid[:-5] + b'[0,"x","y"]]'),
    }[damage]
    with db.transaction(write=True) as session:
        for index, title in enumerate(("Older", name, "Newer")):
            session.add(
                PhotoDraft(
                    id=f"{index:064x}",
                    revision="a" * 64,
                    owner=1,
                    name=title,
                    modified_ns=index + 1,
                    payload=payload if index == 1 else valid,
                )
            )
    page = client.get("/presentations")
    assert page.status_code == 200
    if damage == "binary title":
        assert "Resume Untitled draft · Draft" in page.text
    assert page.text.count("Original details unavailable.") == 1
    assert page.text.count("New presentation") == 2
    assert "Resume Older · Draft" in page.text and "Resume Newer · Draft" in page.text
    assert client.get(f"/presentations/draft/{1:064x}").status_code == 409
    with db.transaction() as session:
        row = session.get(PhotoDraft, f"{1:064x}")
        assert (row.name, row.payload) == (name, payload)


def test_manager_does_not_confirm_a_suffix_as_the_original(shared, sources_ui):
    _, client, db, _, _ = sources_ui
    first, config, _ = shared
    with db.transaction(write=True) as session:
        other = d.create_sequence(session, **dict(config, name="Other"))
        baseline = compact(saved_baseline(session, other.id))
    page = client.get("/presentations")
    response = client.post(
        "/presentations",
        data=dict(
            action="edit",
            source=first,
            csrf_token=field(page, "csrf_token"),
            edit_proof=field(page, "edit_proof"),
        ),
    )
    url = response.location
    with db.transaction(write=True) as session:
        valid = session.query(PhotoDraft).one().payload
        for index, payload in enumerate(
            (
                valid[:-1] + b"," + baseline + b"]",
                valid[:-1] + b",null]",
                valid.replace(b'","contain"', b',"contain"'),
                b'[1,"",[],[],' + baseline + b"]",
                valid.replace(b",[],[", b",{},["),
                valid.replace(f",[],[{first},".encode(), b",[],[9223372036854775808,"),
                valid.replace(b"[[", b"[[" + b" " * (MAX_BYTES - len(valid) - 6), 1),
            )
        ):
            session.add(
                PhotoDraft(
                    id=f"{index:064x}",
                    revision="a" * 64,
                    owner=1,
                    name="Album",
                    modified_ns=index + 1,
                    payload=payload,
                )
            )
    manager = client.get("/presentations").text
    assert "Editing Other" not in manager
    assert manager.count("Original details unavailable.") == 7
    assert "Possible original · Album" in manager
    assert "Original · <strong>Album" in client.get(url).text
    assert client.get(f"/presentations/draft/{0:064x}").status_code == 409


@pytest.mark.parametrize("missing", ["Widget", "Source"])
def test_missing_dependency_is_local(shared, sources_ui, catalog, missing):
    _, client, db, _, root = sources_ui
    target, _, widget = shared
    direct(catalog)
    photo = root / "available.jpg"
    original = photo.read_bytes()
    item = (photo.name, len(original), photo.stat().st_mtime_ns)
    healthy = save_inactive(
        db, Choices("Healthy", str(root), False, "contain", 10, "ordered"), item
    )
    manager = "/presentations"
    url = f"{manager}/{target}"
    page = client.get(manager)

    def post(path=manager, **data):
        return client.post(
            path, data=dict(csrf_token=field(page, "csrf_token"), **data)
        )

    edit = dict(action="edit", source=target, edit_proof=field(page, "edit_proof"))
    copy = dict(action="copy", source=target, original=field(page, "original"))
    deletion = field(page, "delete_proof")
    confirm = field(client.get(url), "confirm")
    draft = post(**edit).location
    for _ in range(PAGE_SIZE):
        assert post(action="create").status_code == 302

    with closing(sqlite3.connect(db.path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        if missing == "Widget":
            conn.execute(
                "UPDATE scene_placement SET widget_id=999 WHERE widget_id=?", (widget,)
            )
        else:
            conn.execute("UPDATE widget SET source_id=999 WHERE id=?", (widget,))

    before = state(db)
    rejected = [
        client.get(url),
        post(url, confirm=confirm),
        post(**edit),
        post(**copy),
        post(url + "/delete", delete_proof=deletion),
    ]
    assert [response.status_code for response in rejected] == [409] * 5
    assert f"A {missing} is missing" in rejected[0].text
    assert state(db) == before

    with db.transaction(write=True) as session:
        select_sequence(session, target if missing == "Source" else healthy)
    before = state(db)
    current = client.get(manager)
    assert current.status_code == 200 and f"A {missing} is missing" in current.text
    assert (
        f'href="{url}"' not in current.text
        and f'action="{url}/delete"' not in current.text
    )
    assert f'name="source" value="{target}"' not in current.text
    following = re.search('href="([^"]+)">Next</a>', current.text)[1]
    assert draft in client.get(unescape(following)).text
    assert client.get(draft).status_code == 200
    assert client.get(f"{manager}/{healthy}").status_code == 200
    assert state(db) == before
    assert photo.read_bytes() == original
    if missing == "Widget":
        assert step(DisplayPlanner(db)).media[0][1] == photo.name
    else:
        assert (
            post(
                action="edit", source=healthy, edit_proof=field(current, "edit_proof")
            ).status_code
            == 302
        )
