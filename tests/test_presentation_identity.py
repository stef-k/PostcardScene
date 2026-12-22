"""Authenticated identification independent of names, position and edit authority."""

import re

from test_presentations import field
from test_saved_configuration import shared as shared

from postcardscene import domain as d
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
