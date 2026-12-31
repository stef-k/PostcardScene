import html
import json
import re

import pytest
from test_canvas_video_browser import browser as browser
from test_photo_drafts import book as book
from test_photo_setup import listener as listener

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
                panel("Behind"),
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
    assert len(state.current.layers) == 4
    assert state.content.layers == (
        ("text_panel", "covered"),
        ("video", "ready"),
        ("image", "ready"),
        ("text_panel", "ready"),
    )
    assert state.remaining == 7
    assert (
        evaluate(controller, 'document.querySelector("main").textContent')
        == "</script><b>hello</b>Behind"
    )
    assert evaluate(controller, "document.images.length") == 1
    now[0] = 2
    state.account_time()
    assert action(state, "pause") == Outcome.OK
    now[0] = 7
    state.account_time()
    assert state.remaining == 5
    assert action(state, "resume") == Outcome.OK
    assert len(state.static.exposure.starts) == 3
    ages = dict(state.static.exposure.starts)
    from test_canvas_video_browser import wait_for

    evaluate(controller, """document.querySelector("video").src="missing";true""")
    wait_for(lambda: evaluate(controller, '!!document.querySelector("video").error'))
    now[0] = 8
    state.tick(lambda: False)
    assert state.current.kind == "rich" and state.remaining == 4
    assert state.content.layers[:2] == (
        ("text_panel", "ready"),
        ("video", "unavailable"),
    )
    assert state.static.exposure.starts == ages
    assert len(state.planner.history[-1].layers) == 3
    assert evaluate(controller, 'document.querySelector("video")===null')


def test_exposure_intersection_and_video_resume():
    from postcardscene.runtime.static_protection import StaticExposure

    now = 0
    age = StaticExposure(lambda: (300, "UTC"), lambda: now)
    age.refresh()
    text = ("text", "Clock")
    p1, p2, p3 = [("photo", (1, n)) for n in "123"]
    age.ready(frozenset((text, p1)))
    now = 290
    age.ready(frozenset((text, p2)))
    age.video(((1, "clip"),), True)
    now = 299
    age.video((), False)
    assert age.deadline == 300
    now = 300
    assert age.check()
    assert age.cutoff(frozenset((text, p3))) < now
    assert age.cutoff(("image", (p2[1], p3[1]))) == 590
    age.ready(("image", (p2[1], p3[1])))
    assert not age.check() and age.deadline == 590


def test_skipped_occurrences_activation_and_source_guard(catalog, book, listener):
    from PIL import Image
    from test_catalog import scan

    from postcardscene import rich_drafts as drafts
    from postcardscene import rich_review
    from postcardscene.playback_configuration import (
        Eligibility,
        resolve_active_sequence,
    )

    db, source, root, _ = catalog
    Image.new("RGB", (60, 40), "blue").save(root / "image.jpg", exif=Image.Exif())
    scan(catalog)
    with db.transaction(write=True) as session:
        widgets = [
            d.create_widget(
                session, name=name, kind="image", configuration={}, source_id=source
            )
            for name in ("left", "right")
        ]
        row = d.create_scene(
            session,
            name="Split",
            layout="split_vertical",
            placements=[(w.name, w.id) for w in widgets],
        )
        legacy = d.create_sequence(
            session,
            name="Old",
            mode="ordered",
            memberships=[(row.id, 12), (row.id, 15)],
        )
        select_sequence(session, legacy.id)
        original = legacy.id
        instance = legacy.instance
    draft = drafts.create(book, "sequence", original, instance=instance)
    with db.transaction(write=True) as session:
        row, data = drafts.read(book, session, draft)
        assert len(data["pending"]) == 2
        drafts.update(row, data, data["show"], {"0": "include"})
        with pytest.raises(ValueError, match="skipped"):
            drafts.review(book, session, row, data)
        data["show"]["scenes"].pop()
        drafts.update(row, data, data["show"], {"1": "remove"})
        proof, *_ = drafts.review(book, session, row, data)
        key = drafts.save(book, session, row, data, proof)
    assert (
        resolve_active_sequence(db, membership_id=1).eligibility
        == Eligibility.UNSUPPORTED_LAYOUT
    )
    with db.transaction() as session:
        proof, _ = rich_review.activation(book, session, key)
    # Ordinary catalog churn under the reviewed Source needs no new consent.
    Image.new("RGB", (30, 40), "yellow").save(root / "early.jpg")
    scan(catalog)
    rich_review.activate(book, key, proof)
    with db.transaction(write=True) as session:
        assert read_playback_settings(session).active_sequence_id == key
        member = d.list_sequence_memberships(session, key)[0]
        assert member.duration_override_seconds == 12
        with pytest.raises(d.DomainError):
            d.update_source(
                session,
                source,
                name="Photos",
                kind="local_directory",
                configuration={"path": str(root), "recursive": False},
                enabled=True,
            )
        args = dict(name="New", mode="ordered", memberships=[(member.scene_id, 12)])
        d.update_sequence(session, key, **args, enabled=False)
        with pytest.raises(d.DomainError):
            d.update_sequence(session, key, **args, enabled=True)
    with pytest.raises(ValueError):
        rich_review.activate(book, key, proof)


def test_rounded_video_removal_never_rejoins(catalog, browser):
    from test_canvas_video_browser import cdp, composition, wait_for
    from test_static_canvas import action, evaluate, machine_at

    from postcardscene.graphics.surfaces import ContentClass
    from postcardscene.runtime.presentation import Outcome

    db, policy, _ = composition(catalog)
    controller, surfaces, _ = browser
    with db.transaction(write=True) as session:
        movie = dict(
            box=rich.FULL,
            opacity=100,
            fit="contain",
            widget=rich.copy_widget(session, d.list_widgets(session)[0]),
        )
        left, right = panel("Left"), panel("Right")
        left.update(box=[0, 0, 5000, 10000], opacity=100)
        right.update(box=[5000, 0, 5000, 10000], opacity=100)
        scene = dict(
            name="Sliver",
            layout="custom",
            transition="cut",
            seconds=None,
            override=None,
            layers=[panel("Under"), movie, left, right],
        )
        with pytest.raises(ValueError, match="Uncover"):
            rich.validate_scene(scene)
        right["box"] = [5002, 0, 4998, 10000]
        identity = rich.insert_scene(
            session, scene, rich.resolve_sources(session, [scene])
        )
        seq = d.create_sequence(
            session, name="Mixed", mode="ordered", memberships=[(identity, None)]
        )
        select_sequence(session, seq.id, reviewed_rich=True)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)

    def resize(width):
        cdp(
            controller,
            "Emulation.setDeviceMetricsOverride",
            dict(width=width, height=600, deviceScaleFactor=1, mobile=False),
        )

    navigate = controller.navigate_frame

    def load(url, **kwargs):
        controller.blank(cancelled=lambda: False)
        resize(3840)
        navigate(url, **kwargs)

    controller.navigate_frame = load
    assert action(state, "next") == Outcome.OK
    assert state.current.kind == "video"
    resize(1920)
    wait_for(lambda: evaluate(controller, "window.postcardScene('status').detached"))
    now[0] = 12
    state.tick(lambda: False)
    assert state.current.kind == "rich" and state.remaining == 18
    assert state.content.layers[0] == ("text_panel", "covered")
    resize(3840)
    wait_for(
        lambda: evaluate(
            controller, "window.postcardScene('status').states[0]==='ready'"
        )
    )
    state.check_static_owner(lambda: False)
    assert state.content.layers[0] == ("text_panel", "ready")
    assert evaluate(controller, 'document.querySelector("video")===null')
    assert surfaces.active == ContentClass.TRUSTED_IMAGE


def test_strip_redistributes_only_decoded_oriented_cells(
    catalog, browser, book, listener, monkeypatch
):
    from PIL import Image
    from test_catalog import scan
    from test_static_canvas import action, evaluate, machine_at

    from postcardscene import rich_review
    from postcardscene.runtime.presentation import Outcome

    db, source, root, policy = catalog
    controller, surfaces, _ = browser
    orientation = Image.Exif()
    orientation[274] = 6
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        Image.new("RGB", (60, 40), "blue").save(root / name, exif=orientation)
    scan(catalog)
    with db.transaction(write=True) as session:
        strip = dict(
            box=rich.FULL,
            opacity=100,
            fit="cover",
            widget=dict(
                name="Strip",
                kind="photo_strip",
                source=rich.binding(d.get_source(session, source)),
                configuration={},
                picks=None,
            ),
        )
        scene = dict(
            name="Strip",
            layout="single",
            transition="cut",
            seconds=None,
            override=None,
            layers=[strip],
        )
        first = rich.insert_scene(
            session, scene, rich.resolve_sources(session, [scene])
        )
        strip["widget"].update(kind="portrait_image_pair", picks=["b.jpg", "c.jpg"])
        pair = rich.insert_scene(session, scene, rich.resolve_sources(session, [scene]))
        scene.update(name="Text", layers=[panel("Text only")])
        second = rich.insert_scene(session, scene, {})
        seq = d.create_sequence(
            session,
            name="Test",
            mode="ordered",
            memberships=[(first, None), (second, None), (pair, None)],
        )
        proof, _ = rich_review.activation(book, session, seq.id)
        key = seq.id
    (root / "a.jpg").rename(root / "missing")
    for name in ("b.jpg", "c.jpg"):
        (root / name).rename(root / (name + ".missing"))
    with pytest.raises(ValueError, match="Layer 1"):
        rich_review.activate(book, key, proof)
    (root / "b.jpg.missing").rename(root / "b.jpg")
    # The strip now has a survivor, but the later pair still needs both cells.
    with pytest.raises(ValueError, match="Layer 1"):
        rich_review.activate(book, key, proof)
    (root / "c.jpg.missing").rename(root / "c.jpg")
    rich_review.activate(book, key, proof)
    from postcardscene.rich_delivery import RichDelivery

    launch = RichDelivery.launch

    def leased_strip(delivery, policy, layers, *args):
        if layers[0]["kind"] == "photo_strip":
            layers = [dict(layers[0], remote=True), *layers[1:]]
        return launch(delivery, policy, layers, *args)

    monkeypatch.setattr(RichDelivery, "launch", leased_strip)
    state = machine_at(db, policy, surfaces, [0.0])
    assert action(state, "next") == Outcome.OK
    assert state.content.layers == (("photo_strip", "partial"),)
    assert state.current.layers[0].media == ((source, "b.jpg"), (source, "c.jpg"))
    assert (
        evaluate(
            controller,
            "Array.from(document.images,x=>[x.naturalWidth,x.naturalHeight])",
        )
        == [[40, 60]] * 2
    )
    # Revocation must remove decoded pixels even on an incremental layout.
    assert evaluate(
        controller, "window.postcardWeather({leases:{0:0}},performance.now())"
    )
    assert evaluate(controller, "document.images.length") == 0
    assert evaluate(controller, "window.postcardScene('status').states") == [
        "unavailable"
    ]
    (root / "missing").rename(root / "a.jpg")
    assert action(state, "next") == Outcome.OK
    assert state.content.layers == (("text_panel", "ready"),)
    assert action(state, "previous") == Outcome.OK
    assert evaluate(controller, "document.images.length") == 2


def test_web_copy_is_fullscreen_and_bound_without_url(catalog, book):
    from postcardscene import rich_drafts as drafts
    from postcardscene import rich_review

    db = catalog[0]
    with db.transaction(write=True) as session:
        source = d.create_source(
            session,
            name="Page",
            kind="web_url",
            configuration={"url": "https://example.org/private-page"},
        )
        widget = d.create_widget(
            session, name="Page", source_id=source.id, kind="web_view", configuration={}
        )
        original = d.create_scene(
            session, name="Site", layout="single", placements=[("main", widget.id)]
        )
        key, instance, source_id = original.id, original.instance, source.id
    draft = drafts.create(book, "scene", key, instance=instance)
    with db.transaction(write=True) as session:
        row, data = drafts.read(book, session, draft)
        assert b"private-page" not in row.payload
        scene = data["show"]["scenes"][0]["scene"]
        mixed = dict(scene, layout="custom", layers=[*scene["layers"], panel("Text")])
        with pytest.raises(ValueError, match="full-screen"):
            rich.validate_scene(mixed)
        proof, *_ = drafts.review(book, session, row, data)
        saved = drafts.save(book, session, row, data, proof)
    with db.transaction(write=True) as session:
        proof, _ = rich_review.activation(book, session, saved)
        d.update_source(
            session,
            source_id,
            name="Page",
            kind="web_url",
            configuration={"url": "https://example.org/new"},
            enabled=True,
        )
    with pytest.raises(ValueError, match="changed"):
        rich_review.activate(book, saved, proof)
    with db.transaction() as session:
        assert read_playback_settings(session).active_sequence_id is None


def test_still_survives_accumulated_canvas_origins(catalog, browser):
    from time import sleep

    from test_static_canvas import action, machine_at

    from postcardscene.runtime.presentation import Outcome

    controller, surfaces, _ = browser
    # Thousands of ephemeral origins stalled Chrome's startup work through
    # a status deadline on the Pi. Seed only loopback engagement preferences.
    legacy = controller._profile.path / "Default"
    legacy.mkdir()
    score = {"lastEngagementTime": 13442955751496008.0, "rawScore": 5.5}
    scores = {
        f"http://127.0.0.1:{port},*": {"setting": score} for port in range(33000, 36300)
    }
    settings = {"exceptions": {"site_engagement": scores}}
    (legacy / "Preferences").write_text(
        json.dumps({"profile": {"content_settings": settings}})
    )
    db, _, _, policy = catalog
    with db.transaction(write=True) as session:
        scene = dict(
            name="Still",
            layout="single",
            transition="cut",
            seconds=320,
            override=None,
            layers=[panel("Hold")],
        )
        identity = rich.insert_scene(session, scene, {})
        seq = d.create_sequence(
            session, name="Long", mode="ordered", memberships=[(identity, None)]
        )
        select_sequence(session, seq.id, reviewed_rich=True)
    now = [0.0]
    state = machine_at(db, policy, surfaces, now)
    assert action(state, "next") == Outcome.OK
    for _ in range(8):
        sleep(0.5)
        now[0] += 0.5
        state.check_static_owner(lambda: False)
        state.tick(lambda: False)
    assert state.remaining == 316
    # Fast hosts may beat the timeout even with the wrong profile.
    assert not (legacy / "History").exists()
