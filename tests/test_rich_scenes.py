import html
import json
import re

import pytest
from test_canvas_video_browser import browser as browser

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


def test_mixed_canvas(catalog, browser):
    from PIL import Image
    from test_canvas_video_browser import composition
    from test_static_canvas import action, evaluate, machine_at

    from postcardscene.catalog import MediaItem
    from postcardscene.runtime.presentation import Outcome

    db, policy, _ = composition(catalog)
    controller, surfaces, _ = browser
    file = catalog[2] / "photo.png"
    Image.new("RGB", (60, 40), "red").save(file)
    with db.transaction(write=True) as session:
        source = d.get_source(session, catalog[1])
        session.add(
            MediaItem(
                source_id=source.id,
                relative_path=file.name,
                media_type="image",
                size_bytes=file.stat().st_size,
                mtime_ns=file.stat().st_mtime_ns,
                seen_generation=1,
                display_width=60,
                display_height=40,
                orientation="landscape",
                metadata_status="ready",
            )
        )

        def media(kind, box):
            return dict(
                box=box,
                fit="cover",
                opacity=100,
                widget=dict(
                    name=kind,
                    kind=kind,
                    configuration={},
                    source=rich.binding(source),
                    picks=None,
                ),
            )

        overlay = panel("</script><b>hello</b>")
        overlay["box"] = [0, 7000, 10000, 3000]
        scene = dict(
            name="Mixed",
            layout="custom",
            transition="fade",
            seconds=12,
            override=7,
            layers=[
                media("video", rich.FULL),
                media("image", [0, 0, 2000, 2000]),
                overlay,
            ],
        )
        identity = rich.insert_scene(
            session, scene, rich.resolve_sources(session, [scene])
        )
        seq = d.create_sequence(
            session, name="Mixed", mode="ordered", memberships=[(identity, 7)]
        )
        select_sequence(session, seq.id, reviewed_rich=True)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    assert action(state, "next") == Outcome.OK
    assert len(state.current.layers) == 3
    assert state.content.layers == (
        ("video", "ready"),
        ("image", "ready"),
        ("text_panel", "ready"),
    )
    assert state.remaining == 7
    assert (
        evaluate(controller, 'document.querySelector("main").textContent')
        == "</script><b>hello</b>"
    )
    assert evaluate(controller, "document.images.length") == 1
    now[0] = 2
    state.account_time()
    assert action(state, "pause") == Outcome.OK
    now[0] = 7
    state.account_time()
    assert state.remaining == 5
    assert action(state, "resume") == Outcome.OK
    assert len(state.static.exposure.starts) == 2
