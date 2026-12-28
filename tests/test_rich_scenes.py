import html
import json
import re

import pytest

from postcardscene import domain as d
from postcardscene import rich_scenes as rich
from postcardscene.settings import read_playback_settings, select_sequence


def panel(body):
    return dict(
        box=rich.FULL,
        fit=None,
        opacity=85,
        widget=dict(
            name="Text",
            source=None,
            picks=None,
            kind="text_panel",
            configuration={"body": body},
        ),
    )


def test_review_and_explicit_selection(sources_ui):
    _, client, db, _, _ = sources_ui
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', client.get("/presentations").text
    )[1]
    result = client.post("/presentations/rich", data={"csrf_token": token})
    url = result.location
    page = client.get(url)
    state = json.loads(html.unescape(re.search('data-state="([^"]+)"', page.text)[1]))
    show = state["show"]
    scene = show["scenes"][0]["scene"]
    scene["layers"] = [panel("  <script>\r\nHello  ")]

    def post(action, **extra):
        return client.post(
            url,
            headers={"X-CSRFToken": token},
            json=dict(action=action, revision=state["revision"], **extra),
        )

    scene["layers"][0]["box"][0] = True
    assert post("update", show=show, decisions={}).status_code == 409
    scene["layers"][0]["box"][0] = 0
    update = post("update", show=show, decisions={})
    assert update.status_code == 200, update.text
    assert post("update", show=show, decisions={}).status_code == 409
    state["revision"] = update.json["revision"]
    proof = post("review").json["proof"]
    saved = post("save", proof=proof)
    confirm = client.get(saved.json["url"])
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id is None
        assert d.list_widgets(session)[0].configuration == dict(body="<script>\nHello")
        with pytest.raises(ValueError):
            select_sequence(session, 1)
    signed = re.search('name="proof" value="([^"]+)"', confirm.text)[1]
    assert (
        client.post(
            saved.json["url"], data=dict(csrf_token=token, proof=signed)
        ).status_code
        == 302
    )
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id == 1
