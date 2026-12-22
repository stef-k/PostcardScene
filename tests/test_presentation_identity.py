"""Authenticated identification independent of names, position and edit authority."""

import re

import pytest
from test_guided_photos import direct
from test_presentations import field
from test_saved_configuration import shared as shared

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene.draft_snapshot import Content, encode
from postcardscene.draft_store import PhotoDraft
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
    with db.transaction(write=True) as session:
        select_sequence(session, first)
    assert client.get("/presentations").text.count("is selected. Preview") == 2
    with db.transaction(write=True) as session:
        select_sequence(session, None)
        d.remove_sequence(session, second)
        d.remove_sequence(session, first)
    assert client.get("/presentations").text.count("Original no longer available.") == 2
    with db.transaction(write=True) as session:
        assert d.create_sequence(session, **config).id == first
    assert client.get("/presentations").text.count("Original no longer available.") == 2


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


def test_unreadable_metadata_is_local(sources_ui):
    _, client, db, _, _ = sources_ui
    with db.transaction(write=True) as session:
        valid = encode(Content("Album", "3"))
        for index, payload in enumerate(
            (valid, valid.replace(b"[1,", b"[2,"), valid[:-5] + b'[0,"x","y"]]')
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
    page = client.get("/presentations")
    assert page.text.count("Original details unavailable.") == 2
    assert page.text.count("New presentation") == 1
    assert (
        len(set(re.findall('aria-label="Resume Album · Draft ([^"]+)"', page.text)))
        == 3
    )
