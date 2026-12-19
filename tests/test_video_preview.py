"""Authenticated setup video over real private IPC."""

import re

import pytest
from test_photo_setup import listener as listener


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
