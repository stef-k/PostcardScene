"""Authenticated setup video over real private IPC."""

import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from time import monotonic
from unittest.mock import patch

import pytest
from test_mounted_photos import mounted_worker
from test_photo_setup import listener as listener

from postcardscene.photo_client import photos
from postcardscene.preview_reader import read_video


@pytest.fixture
def selection(sources_ui, listener):
    app, client, _, _, root = sources_ui
    item = root / "clip.mp4"
    item.write_bytes(bytes(range(256)) * 1025)
    token = re.search(
        r'name="csrf_token"[^>]*value="([^"]+)"', client.get("/sources/new").text
    )[1]
    form = dict(
        csrf_token=token, kind="local_directory", path=str(root), name=item.name
    )
    editor = client.post(
        "/presentations",
        data=dict(action="create", csrf_token=token),
        follow_redirects=True,
    )
    form["draft"] = editor.request.path.split("/")[-1]
    result = client.post("/setup/video", data=form)
    assert result.status_code == 200
    return client, item, form, result.json["url"]


def test_ranges(selection):
    client, item, _, url = selection
    data = item.read_bytes()
    for header, start, end in [
        (None, 0, len(data)),
        ("bytes=201000-", 201000, len(data)),
        ("bytes=5-131072", 5, 131073),
        ("bytes=-12", len(data) - 12, len(data)),
    ]:
        response = client.get(url, headers={"Range": header} if header else {})
        assert response.status_code == (206 if header else 200)
        assert response.headers["Accept-Ranges"] == "bytes"
        assert response.content_length == end - start
        if header:
            assert (
                response.headers["Content-Range"]
                == f"bytes {start}-{end - 1}/{len(data)}"
            )
        assert response.data == data[start:end]
        response.close()
    result = client.get(url, headers={"Range": f"bytes={len(data)}-"})
    assert (
        result.status_code == 416
        and result.headers["Content-Range"] == f"bytes */{len(data)}"
    )


def test_access_and_invalid_ranges(selection):
    client, item, form, url = selection
    assert (
        client.application.test_client()
        .get(url, headers={"Range": "bytes=0-"})
        .status_code
        == 401
    )
    assert (
        client.post("/setup/video", data=form | dict(csrf_token="")).status_code == 400
    )
    assert client.post("/setup/video", data=form | dict(draft="")).status_code == 400
    for headers in [
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": "https://wrong.example"},
        {"Referer": "http://localhost:9000/"},
    ]:
        assert (
            client.get(url, headers=headers | {"Range": "bytes=0-"}).status_code == 403
        )
        assert (
            client.post("/setup/video", data=form, headers=headers).status_code == 403
        )
    for invalid in ("items=1-2", "bytes=1-2,4-5", "bytes=3-2", "bytes=-"):
        result = client.get(url, headers={"Range": invalid})
        assert result.status_code == 400 and result.json == {"error": "invalid_range"}
    assert client.head(url).content_length == item.stat().st_size
    with client.session_transaction() as session:
        session["csrf_token"] = "another-session"
    assert client.get(url).status_code == 404


def test_replacement_and_authority(selection):
    client, item, form, url = selection
    for changes in (
        {"name": "../clip.mp4"},
        {"path": str(item.parent.parent)},
        {"name": "photo.jpg"},
    ):
        assert client.post("/setup/video", data=form | changes).status_code == 400
    response = client.get(url, buffered=False)
    original = item.rename(item.with_suffix(".old"))

    shutil.copy2(original, item)
    assert len(response.data) == 65536
    response.close()
    assert client.get(url, headers={"Range": "bytes=0-"}).status_code == 409
    item.unlink()
    item.symlink_to(original)
    assert client.get(url).status_code == 400
    item.unlink()
    result = client.get(url)
    assert result.status_code == 503 and result.json == {"error": "unavailable"}


def test_backpressure_and_cancel(selection, listener):
    client, item, _, url = selection
    with client.get(url, buffered=False) as first:
        for i in range(10):
            with client.get(url, headers={"Range": f"bytes={i}-{i + 2}"}) as seek:
                assert seek.status_code == 206
                assert seek.data == bytes(range(i, i + 3))
        with client.get(url, buffered=False) as second:
            assert first.status_code == second.status_code == 200
            assert client.get(url).json == {"error": "busy"}
            assert photos("browse", str(item.parent))["folders"] == []
    for job in listener.previews.jobs:
        job.join(1)
        assert not job.is_alive()
    with client.get(url, headers={"Range": "bytes=-1"}) as result:
        assert result.data == b"\xff"


def blocked_reader(connection, policy, packet, *, stage):
    root = policy.allowed_roots[0]
    pread = os.pread

    def block(*args):
        if stage == "later" and args[2] == 0:
            return pread(*args)
        (root / "waiting").touch()
        with (root / "fifo").open("rb"):
            raise AssertionError

    target = "postcardscene.preview_reader._pin" if stage == "open" else "os.pread"
    with patch(target, block):
        read_video(connection, policy, packet)


@pytest.mark.parametrize("stage", ["open", "first", "later"])
def test_disconnect_during_storage(selection, listener, monkeypatch, stage):
    from postcardscene.runtime import preview_workers

    client, item, _, url = selection
    os.mkfifo(item.parent / "fifo")
    waiting = item.parent / "waiting"
    monkeypatch.setattr(
        preview_workers, "read_video", partial(blocked_reader, stage=stage)
    )
    start = monotonic()
    with client.get(
        url, environ_overrides={"waitress.client_disconnected": waiting.exists}
    ) as response:
        if stage == "later":
            assert len(response.data) == 65536
        else:
            assert response.status_code == 503
    assert waiting.exists()
    for job in listener.previews.jobs:
        job.join(1)
        assert not job.active()
    assert monotonic() - start < 3


def mounted_video(connection, policy, packet, *, failure=None):
    mounted_worker(
        connection, policy, reader=partial(read_video, packet=packet), failure=failure
    )


def stalled_video(connection, policy, packet):
    share = policy.allowed_roots[0] / "share"

    def stall(*args):
        (share / "reading").touch()
        with (share / "blocked").open("rb"):
            raise AssertionError

    with patch.object(os, "pread", stall):
        mounted_video(connection, policy, packet)


def verify_video_stall(root, client, post, progress, wait_for, monkeypatch):
    from test_presentations import start

    from postcardscene.runtime import preview_workers

    share = root / "share"
    item = share / "clip.mp4"
    item.write_bytes(b"recording")
    draft = start(post)[0].split("/")[-1]
    with monkeypatch.context() as patcher, ThreadPoolExecutor(1) as pool:
        patcher.setattr(preview_workers, "read_video", mounted_video)
        url = post(
            "/setup/video",
            draft=draft,
            kind="mounted_directory",
            path=str(share),
            name=item.name,
        ).json["url"]
        patcher.setattr(preview_workers, "read_video", stalled_video)
        result = pool.submit(client.get, url)
        wait_for(lambda: (share / "reading").exists())
        progress()
        assert photos("browse", str(root))["folders"]
        assert result.result(timeout=5).status_code == 504
        patcher.setattr(preview_workers, "read_video", mounted_video)
        with client.get(url) as recovered:
            assert recovered.data == b"recording"
        patcher.setattr(
            preview_workers, "read_video", partial(mounted_video, failure="replacement")
        )
        assert client.get(url, headers={"Range": "bytes=-2"}).status_code == 409
    # Same path and inode now covered by the real local mount.
    assert client.get(url).status_code == 503


def test_mounted_declaration_revokes_local_preview(selection, catalog):
    from test_guided_photos import declare_mount

    client, item, form, url = selection
    with client.get(url, buffered=False) as active:
        declare_mount(catalog[0], item.parent)
        assert client.post("/setup/video", data=form).status_code == 409
        assert client.get(url).status_code == 409
        assert client.head(url).status_code == 409
        assert client.get(url, headers={"Range": "bytes=0-3"}).status_code == 409
        network = form | dict(kind="mounted_directory")
        assert client.post("/setup/video", data=network).status_code == 503
        assert len(active.data) == 65536


def test_draft_reserves_descendants_but_allows_direct_parent_and_sibling(selection):
    client, item, form, parent_url = selection
    editor = "/presentations/draft/" + form["draft"]
    revision = re.search(r'data-revision="(.*?)"', client.get(editor).text)[1]
    share = item.parent / "share"
    child, sibling = share / "child", item.parent / "share2"
    for folder in (child, sibling):
        folder.mkdir(parents=True)
        shutil.copyfile(item, folder / item.name)
    nested = form | dict(path=str(child))
    url = client.post("/setup/video", data=nested).json["url"]
    with client.get(url, buffered=False) as active:
        changed = client.post(
            editor,
            data=form
            | dict(
                action="add",
                revision=revision,
                kind="mounted_directory",
                path=str(share),
                scope="direct",
            ),
        )
        assert changed.status_code == 200
        assert len(active.data) == 65536
    assert client.post("/setup/video", data=nested).status_code == 409
    assert client.head(url).status_code == 409
    recursive = form | dict(
        action="add", revision=changed.json["revision"], scope="recursive"
    )
    assert client.post(editor, data=recursive).status_code == 409
    other = client.post("/setup/video", data=form | dict(path=str(sibling))).json["url"]
    with client.get(parent_url) as parent, client.get(other) as adjacent:
        assert parent.data == adjacent.data == item.read_bytes()
    delete = form | dict(
        action="delete", id=form["draft"], revision=changed.json["revision"]
    )
    assert client.post("/presentations", data=delete).status_code == 302
    assert client.head(parent_url).status_code == 409


def test_declaration_during_range_read(selection, catalog, monkeypatch):
    from test_guided_photos import declare_mount

    from postcardscene.photo_client import PhotoClient

    client, item, _, url = selection
    exchange = PhotoClient.exchange

    def declare_after_read(self, *args):
        reply = exchange(self, *args)
        if reply.startswith(b"+"):
            declare_mount(catalog[0], item.parent)
        return reply

    monkeypatch.setattr(PhotoClient, "exchange", declare_after_read)
    result = client.get(url, headers={"Range": "bytes=-4"})
    assert result.status_code == 409 and result.json == {"error": "stale"}
