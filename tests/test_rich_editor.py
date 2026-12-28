"""Rich editor corrections at the authenticated draft and kiosk boundaries."""

import html
import json
import re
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


def test_pending_geometry(kiosk, draft):
    client, url, _ = draft
    kiosk("""var x=document.querySelector('[aria-label="X percent"]'),
        w=document.querySelector('[aria-label="Width percent"]');
        w.value='30';x.value='7.91';apply.click()""")
    wait_for(
        lambda: kiosk(
            "document.querySelector('#status').textContent.startsWith('Draft saved')"
        )
    )
    revision = client.get(url + "?status=1").json
    kiosk("""x.value='70.01';x.dispatchEvent(new Event('input'));apply.click();
        var box=document.querySelector('.box.selected');box.focus();
        box.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}))""")
    assert kiosk("x.value") == "70.01"
    kiosk("document.querySelector('#cancel').click()")
    assert kiosk("x.value") == "7.91"
    assert client.get(url + "?status=1").json == revision
