"""Authenticated setup video over real private IPC."""

import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from functools import partial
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
    assert client.post("/setup/video").status_code == 400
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
    with (
        client.get(url, buffered=False) as first,
        client.get(url, buffered=False) as second,
    ):
        assert first.status_code == second.status_code == 200
        assert client.get(url).json == {"error": "busy"}

        assert photos("browse", str(item.parent))["folders"] == []
    for job in listener.previews.jobs:
        job.join(1)
        assert not job.is_alive()
    with client.get(url, headers={"Range": "bytes=-1"}) as result:
        assert result.data == b"\xff"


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
    from postcardscene.runtime import preview_workers

    share = root / "share"
    item = share / "clip.mp4"
    item.write_bytes(b"recording")
    with monkeypatch.context() as patcher, ThreadPoolExecutor(1) as pool:
        patcher.setattr(preview_workers, "read_video", mounted_video)
        url = post(
            "/setup/video", kind="mounted_directory", path=str(share), name=item.name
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
