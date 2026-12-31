"""Rich editor corrections at the authenticated draft and kiosk boundaries."""

import html
import json
import re
from copy import deepcopy
from threading import Thread

import pytest
from PIL import Image
from test_canvas_video_browser import browser as browser
from test_canvas_video_browser import cdp, wait_for
from test_catalog import scan
from test_photo_setup import listener as listener
from test_static_canvas import evaluate
from werkzeug.serving import make_server

from postcardscene import domain as d
from postcardscene import rich_scenes as rich
from postcardscene.rich_drafts import blank


@pytest.fixture
def draft(sources_ui):
    _, client, *_ = sources_ui
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', client.get("/presentations").text
    )[1]
    url = client.post("/presentations/rich", data={"csrf_token": token}).location
    return client, url, token


def test_nested_picks(draft, catalog, listener):
    client, url, token = draft
    db, _, root, _ = catalog
    album = root / "album"
    album.mkdir()
    Image.new("RGB", (20, 30)).save(album / "a.jpg")
    (root / "link").symlink_to(album)
    scan(catalog)
    state = json.loads(
        html.unescape(re.search('data-state="([^"]+)"', client.get(url).text)[1])
    )
    show = state["show"]
    layer = show["scenes"][0]["scene"]["layers"][0]
    key = state["sources"][0]["key"]
    layer.update(
        fit="cover",
        widget=dict(
            name="Photos", kind="image", configuration={}, source=key, picks=None
        ),
    )

    def post(action, expected=200, **fields):
        response = client.post(
            url,
            headers={"X-CSRFToken": token},
            json=dict(action=action, revision=state["revision"], **fields),
        )
        assert response.status_code == expected, response.text
        state.update(response.json)
        return response.json

    with db.transaction(write=True) as session:
        direct = rich.binding(
            d.create_source(
                session,
                name="Direct",
                kind="local_directory",
                configuration={"path": str(root), "recursive": False},
            )
        )
    layer["widget"]["source"] = direct
    post("update", show=show, decisions={})
    post("picker", expected=409, index=0, source=direct, folder="album")
    layer["widget"]["picks"] = ["album/a.jpg"]
    post("update", expected=409, show=show, decisions={})
    layer["widget"].update(source=key, picks=None)
    post("update", show=show, decisions={})
    assert len(post("sample", index=0)["layers"][0]["samples"]) == 1
    assert post("picker", index=0, source=key)["folders"] == ["album"]
    assert post("picker", index=0, source=key, folder="album")["names"] == [
        "album/a.jpg"
    ]
    for folder in ("../album", "album/" * 16 + "deep", "link"):
        post("picker", expected=409, index=0, source=key, folder=folder)
    layer["widget"]["picks"] = ["album/a.jpg"]
    post("update", show=show, decisions={})
    post("save", proof=post("review")["proof"])
    with db.transaction() as session:
        assert d.photo_picks(session, d.list_widgets(session)[0]) == ("album/a.jpg",)


def test_pick_storage(draft, catalog):
    client, url, token = draft

    def read():
        return json.loads(
            html.unescape(re.search('data-state="([^"]+)"', client.get(url).text)[1])
        )

    state = read()
    show = state["show"]
    source = state["sources"][0]["key"]
    picks = []
    layer = show["scenes"][0]["scene"]["layers"][0]
    layer.update(
        fit="cover",
        widget=dict(
            name="Photos", kind="image", configuration={}, source=source, picks=picks
        ),
    )

    def post(action, **fields):
        return client.post(
            url,
            headers={"X-CSRFToken": token},
            json=dict(action=action, revision=state["revision"], **fields),
        )

    for i in range(6):
        folder = "/".join(["a" * 200] * 3 + ["b" * 100 + str(i)])
        picks.extend(f"{folder}/{n:03}.jpg" for n in range(128))
    assert len(picks) == 768 and sum(len(p.encode()) for p in picks) == 546_816

    def rejected(limit):
        before = read()
        response = post("update", show=show, decisions={})
        assert response.status_code == 409
        assert limit in response.json["error"]
        after = read()
        assert after["revision"] == before["revision"]
        assert after["show"] == before["show"]

    rejected("192 KiB")
    # 512 bytes each, including both separators and the multibyte folder.
    picks[:] = ["é" * 125 + "/" + "a" * 253 + f"/{n:03}.jpg" for n in range(384)]
    picks[0] = "x" + picks[0]
    rejected("192 KiB")
    picks[0] = picks[0][1:]
    scenes = show["scenes"]
    scenes.extend(dict(key=k, scene=deepcopy(scenes[0]["scene"])) for k in ("1", "2"))
    last = scenes[-1]["scene"]["layers"][0]["widget"]["picks"]
    del last[256:]
    response = post("update", show=show, decisions={})
    assert response.status_code == 200, response.text
    state.update(response.json)
    assert read()["show"] == show
    last[0] = "x" + last[0]
    rejected("512 KiB")


def test_delete_rich_dependencies(draft, catalog):
    client, _, token = draft
    db, source, *_ = catalog
    with db.transaction(write=True) as session:
        scene = blank()
        scene["layers"][0].update(
            fit="cover",
            widget=dict(
                name="Strip",
                kind="photo_strip",
                configuration={},
                source=rich.binding(d.get_source(session, source)),
                picks=None,
            ),
        )
        identity = rich.insert_scene(
            session, scene, rich.resolve_sources(session, [scene])
        )
        widget = d.list_widgets(session)[0].id
        text = d.create_widget(
            session, name="Text", kind="text_panel", configuration={"body": "Hello"}
        ).id
        seq = d.create_sequence(
            session, name="Inactive", mode="ordered", memberships=[(identity, None)]
        ).id

    def delete(path):
        assert client.post(path, data=dict(csrf_token=token)).status_code == 302

    scene_path = f"/scenes/{identity}/delete"
    widget_path = f"/widgets/{widget}/delete"
    delete(scene_path)
    with db.transaction(write=True) as session:
        assert d.get_scene(session, identity)
        d.remove_sequence(session, seq)
    assert scene_path in client.get("/scenes").text
    delete(widget_path)
    delete(scene_path)
    page = client.get("/widgets").text
    assert widget_path in page and f"/widgets/{text}/delete" in page
    delete(f"/widgets/{text}/delete")
    delete(widget_path)
    with db.transaction() as session:
        assert not d.list_scenes(session) and not d.list_widgets(session)
        assert d.get_source(session, source)
    delete(f"/sources/{source}/delete")
    with db.transaction() as session:
        assert not d.list_sources(session)


@pytest.fixture
def kiosk(draft, browser):
    from flask import request

    client, url, _ = draft
    controller = browser[0]
    app = client.application

    def local_headers(response):
        request.environ["postcardscene.visit"] = True
        return response

    # Exercise the production sandbox response policy with the authenticated
    # test session. Keep its Flask-Login user agent binding on loopback.
    app.after_request_funcs[None].append(local_headers)

    def serve(environ, start):
        if environ["PATH_INFO"] == "/":
            start("200 OK", [("Content-Type", "text/html")])
            return [
                f'<iframe sandbox="allow-scripts allow-same-origin allow-forms" src="{url}"></iframe>'.encode()
            ]
        environ["HTTP_USER_AGENT"] = client.environ_base["HTTP_USER_AGENT"]
        return app(environ, start)

    with make_server("127.0.0.1", 0, serve, threaded=True) as server:
        app.config["WEB_BIND_PORT"] = server.server_port
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            controller.blank()
            origin = f"http://127.0.0.1:{server.server_port}/"
            cookie = client.get_cookie(app.config["SESSION_COOKIE_NAME"])
            cdp(
                controller,
                "Network.setCookie",
                dict(url=origin, name=cookie.key, value=cookie.value),
            )
            cdp(controller, "Page.navigate", dict(url=origin))
            wait_for(
                lambda: evaluate(
                    controller,
                    "window.frames[0]?.document.querySelector('#editor')?.disabled===false",
                )
            )
            yield lambda js: evaluate(controller, "with(frames[0]) {" + js + "}")
        finally:
            server.shutdown()
            thread.join()


def test_kiosk_confirmation(kiosk):
    kiosk("addScene.click();removeScene.focus();removeScene.click()")
    assert kiosk("document.activeElement.textContent") == "Cancel"
    kiosk("document.activeElement.click()")
    wait_for(lambda: kiosk("document.activeElement===removeScene"))
    assert kiosk("scenes.children.length") == 2
    kiosk(
        "removeScene.click();document.querySelector('dialog button:last-of-type').click()"
    )
    wait_for(lambda: kiosk("scenes.children.length===1"))
    kiosk("deleteDraft.click()")
    assert (
        kiosk("document.querySelector('dialog button:last-of-type').textContent")
        == "Delete draft"
    )
    kiosk("document.querySelector('dialog button:last-of-type').click()")
    wait_for(lambda: kiosk("location.pathname==='/presentations'"))


def test_kiosk_nested_selection(kiosk, catalog, listener):
    album = catalog[2] / "album"
    album.mkdir()
    Image.new("RGB", (20, 30)).save(album / "a.jpg")
    kiosk("""kind.value='image';kind.dispatchEvent(new Event('change'));
        source.selectedIndex=1;source.dispatchEvent(new Event('change'));pick.click()""")
    wait_for(lambda: kiosk("picks.querySelector('button')?.textContent==='Open album'"))
    kiosk("picks.querySelector('button').click()")
    wait_for(
        lambda: kiosk(
            "picks.querySelector('label')?.textContent.trim()==='album/a.jpg'"
        )
    )
    kiosk("picks.querySelector('input').click();picks.querySelector('button').click()")
    wait_for(lambda: kiosk("picks.querySelector('button')?.textContent==='Open album'"))
    assert kiosk("chosen.textContent") == "1 selected"
    kiosk("whole.focus();whole.click()")
    assert kiosk("decision.open")
    assert kiosk("document.activeElement.textContent") == "Cancel"
    kiosk("document.activeElement.click()")
    wait_for(lambda: kiosk("!document.querySelector('dialog').open"))
    assert kiosk("chosen.textContent") == "1 selected"


@pytest.mark.parametrize("target", ["box", "kind", "source"])
def test_pending_geometry(kiosk, draft, browser, target):
    client, url, _ = draft
    if target == "source":
        kiosk("kind.value='image';kind.dispatchEvent(new Event('change'))")
    kiosk("""var x=document.querySelector('[aria-label="X percent"]'),
        w=document.querySelector('[aria-label="Width percent"]');
        w.value='30';x.value='7.91';apply.click()""")
    wait_for(
        lambda: kiosk(
            "document.querySelector('#status').textContent.startsWith('Draft saved')"
        )
    )
    revision = client.get(url + "?status=1").json
    typed = "12.34" if target == "source" else "70.01"
    kiosk(f"x.focus();x.value='{typed}';x.dispatchEvent(new Event('input'))")
    if target != "source":
        kiosk("apply.click()")

    def press(key, code, modifiers=0):
        for event in ("rawKeyDown", "keyUp"):
            cdp(
                browser[0],
                "Input.dispatchKeyEvent",
                dict(
                    type=event, key=key, windowsVirtualKeyCode=code, modifiers=modifiers
                ),
            )

    if target == "box":
        kiosk("document.querySelector('.box.selected').focus()")
        press("ArrowRight", 39)
    else:
        for _ in range(20):
            if kiosk(f"document.activeElement==={target}"):
                break
            press("Tab", 9, 8)
        assert kiosk(f"document.activeElement==={target}")
        press("ArrowDown", 40)
        assert kiosk(f"{target}.value") == ""
        assert kiosk(
            "document.querySelector('#status').textContent.startsWith('Apply or cancel')"
        )
    assert kiosk("x.value") == typed
    kiosk("document.querySelector('#cancel').click()")
    assert kiosk("x.value") == "7.91"
    assert client.get(url + "?status=1").json == revision
    if target != "box":
        kiosk(f"{target}.focus()")
        press("ArrowDown", 40)
        assert kiosk(f"{target}.selectedIndex") == 1


def test_empty_layout_preview(kiosk):
    kiosk("frameElement.style='width:1920px;height:1080px;border:none'")
    kiosk("preset.value='split_vertical';tryPreset.click()")
    assert kiosk("""[...canvas.children].filter(n => n.getClientRects().length)
        .map(n => [n.offsetLeft, n.offsetWidth, n.textContent]).sort()""") == [
        [0, 960, "1"],
        [960, 960, "2"],
    ]
    kiosk("cancelPreset.click()")
    assert kiosk("!boxes.hidden && boxes.childElementCount===1")


def test_frame_and_text_review(kiosk):
    kiosk(r"""frameElement.style='width:1366px;height:768px;border:none';
        target.value='900×1200';target.dispatchEvent(new Event('change'));
        kind.value='text_panel';kind.dispatchEvent(new Event('change'));
        body.value='Όμβροι\njazz';body.dispatchEvent(new Event('input'))""")
    assert kiosk("view.clientHeight<=document.getElementById('scroll').clientHeight")
    assert kiosk("getComputedStyle(canvas.firstChild.firstChild).overflow==='visible'")
    kiosk("""arrange.click();document.getElementById('scroll').scrollTop=300;
        arrange.click();""")
    assert kiosk("document.getElementById('scroll').scrollTop===0")
    kiosk("""add.click();kind.value='text_panel';kind.dispatchEvent(new Event('change'));
    for (const field of [...numbers.querySelectorAll('input')].slice(2)) {
        field.value='10';field.dispatchEvent(new Event('input'));
    }
    apply.click();body.value='é'.repeat(240);body.dispatchEvent(new Event('input'));
    review.click()""")
    wait_for(lambda: kiosk("!confirmSave.hidden"))
    assert kiosk("confirmSave.textContent.includes('900×1200')")
    assert kiosk(
        "confirmSave.querySelector('li div:last-child').textContent.includes('truncated')"
    )
    assert kiosk("/^(é)+…$/.test(canvas.firstChild.textContent)")
    kiosk("target.value='1920×1080';target.dispatchEvent(new Event('change'))")
    assert kiosk("confirmSave.hidden")
    kiosk("stack.lastChild.click();review.focus();review.click()")
    wait_for(lambda: kiosk("!confirmSave.hidden"))
    kiosk("confirmSave.querySelector('li div:last-child button').click()")
    assert kiosk("document.activeElement.id") == "body"
    assert kiosk("body.value") == "é" * 240
    kiosk("body.value='Port';body.dispatchEvent(new Event('input'));review.click()")
    wait_for(lambda: kiosk("!confirmSave.hidden"))
    assert kiosk("!confirmSave.textContent.includes('truncated')")


def test_immich_picker_keeps_order_and_page_on_retry(kiosk, catalog, monkeypatch):
    from test_immich import prepare_immich, row

    from postcardscene.connections import ipc, records

    saved = prepare_immich(monkeypatch)
    with catalog[0].transaction(write=True) as db:
        records.save(db, None, saved)
    busy = True
    offline = True

    def browse(op, **fields):
        if op != "browse":
            raise records.Fault("offline")
        if fields["view"] == "albums":
            return dict(items=[], page=1, session="albums")
        second = fields["session"] == "library" and fields["direction"] == (
            "next" if busy else "retry-next"
        )
        if second and busy:
            raise records.Fault("busy")
        if second and offline:
            return dict(reason="network", retry=True)
        n = 2 if second else 1
        asset = dict(
            id=row(n=n)["id"],
            name=f"Sunset {n}.jpg",
            kind="IMAGE",
            width=800,
            height=600,
            available=True,
        )
        return dict(items=[asset], page=n, session="library", more=not second)

    monkeypatch.setattr(ipc, "call", browse)
    kiosk("location.reload()")
    key = saved.instance + saved.revision
    wait_for(
        lambda: kiosk(
            f"document.querySelector('#editor:enabled')?.dataset.state.includes('{key}')"
        )
    )
    kiosk(f"""kind.value='image';kind.dispatchEvent(new Event('change'));
        source.value='{key}';source.dispatchEvent(new Event('change'));browseImmich.click()""")
    wait_for(lambda: kiosk("immichPicker.open"))
    kiosk("immichLibrary.click()")
    wait_for(lambda: kiosk("immichItems.textContent.includes('Sunset 1.jpg')"))
    kiosk(
        """immichItems.querySelector('[data-asset]').click();
        immichItems.lastElementChild.focus();immichItems.lastElementChild.click()"""
    )
    wait_for(lambda: kiosk("!!immichPicker.querySelector('[data-retry]')"))
    assert kiosk("immichPicker.querySelector('[data-retry]').textContent") == "Retry"
    assert kiosk("immichItems.textContent.includes('Sunset 1.jpg')")
    busy = False
    kiosk("immichPicker.querySelector('[data-retry]').click()")
    wait_for(lambda: kiosk("immichMessage.textContent.includes('Network unavailable')"))
    assert kiosk("document.activeElement.textContent") == "Retry"
    assert kiosk("immichItems.textContent.includes('Sunset 1.jpg')")
    offline = False
    kiosk("document.activeElement.click()")
    wait_for(lambda: kiosk("immichItems.textContent.includes('Sunset 2.jpg')"))
    kiosk(
        """immichItems.querySelector('[data-asset]').click();
        const move = immichPicks.querySelectorAll('button')[1];
        move.focus();move.click()"""
    )
    assert kiosk("document.activeElement===immichPicks.children[1]")
    assert "Sunset 2.jpg" in kiosk("document.activeElement.textContent")
    kiosk("immichPicks.lastElementChild.click()")
    summary = kiosk("remoteSummary.textContent")
    assert summary.index("Sunset 2.jpg") < summary.index("Sunset 1.jpg")
