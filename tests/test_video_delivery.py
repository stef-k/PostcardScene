"""C2 authority tests use the real local pin, FD handoff and HTTP reader."""

import http.client
from contextlib import closing
from multiprocessing import active_children
from urllib.parse import urlsplit

import pytest

from postcardscene.filesystem_source import PathPolicy
from postcardscene.graphics._capability import Deadline
from postcardscene.video_delivery import VideoDelivery
from postcardscene.video_file import VideoSource
from postcardscene.video_selection import SelectedVideo

CONTENT = b"0123456789"


def request(url, route="", headers=(), *, method="GET"):
    target = urlsplit(url)
    with closing(
        http.client.HTTPConnection(target.hostname, target.port, timeout=1)
    ) as connection:
        connection.putrequest(
            method,
            target.path + route,
            skip_host=any(key.lower() == "host" for key, _ in headers),
        )
        for key, value in headers:
            connection.putheader(key, value)
        connection.endheaders()
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()


@pytest.fixture
def delivery(tmp_path):
    movie = tmp_path / "private-movie.webm"
    movie.write_bytes(CONTENT)
    info = movie.stat()
    selected = SelectedVideo(1, movie.name, info.st_size, info.st_mtime_ns)
    source = VideoSource(1, "local_directory", str(tmp_path), True)
    handle = VideoDelivery()
    before = active_children()
    try:
        handle.start(selected, source, PathPolicy([tmp_path]), Deadline(4))
        url = handle.url
        # A new pathname target, even under the same Source, isn't authorized.
        movie.rename(tmp_path / "pinned-original")
        movie.write_bytes(b"012345678X")
        yield url
    finally:
        handle.close()
    assert active_children() == before
    with pytest.raises(ConnectionRefusedError):
        request(url)


def test_presentation_routes_are_private_and_have_no_referrer_or_cache(delivery):
    code, headers, page = request(delivery)
    assert code == 200 and b"<video " in page and b"private-movie" not in page
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cache-Control"] == "no-store"
    assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "Access-Control-Allow-Origin" not in headers
    for route, request_headers in [
        ("other", ()),
        ("media?different", ()),
        ("media", [("Origin", "https://not-the-canvas.test")]),
        ("media", [("Sec-Fetch-Site", "same-site")]),
        ("media", [("Host", "localhost")]),
        ("media", [("Host", urlsplit(delivery).netloc)] * 2),
    ]:
        assert request(delivery, route, request_headers)[::2] == (404, b"")
    assert request(delivery.rsplit("/", 2)[0] + "/wrong/", "media")[::2] == (404, b"")
    assert request(delivery, "media", method="OPTIONS")[::2] == (404, b"")


def test_pinned_bytes_for_full_and_exact_ranges(delivery):
    for value, expected, content_range in [
        (None, CONTENT, None),
        ("bytes=0-2", b"012", "bytes 0-2/10"),
        ("bytes=3-5", b"345", "bytes 3-5/10"),
        ("bytes=8-", b"89", "bytes 8-9/10"),
        ("bytes=-3", b"789", "bytes 7-9/10"),
        ("bytes=9-100", b"9", "bytes 9-9/10"),
    ]:
        headers = [("Range", value)] if value else ()
        status, response, data = request(delivery, "media", headers)
        assert status == (206 if value else 200)
        assert data == expected
        assert response["Cache-Control"] == "no-store"
        assert response["Accept-Ranges"] == "bytes"
        assert response.get("Content-Range") == content_range
        assert int(response["Content-Length"]) == len(expected)


def test_invalid_ranges_are_empty_and_do_not_retire_valid_authority(delivery):
    malformed = (
        "bytes=-",
        "bytes=-0",
        "bytes=3-2",
        "bytes=10-",
        "items=0-1",
        "bytes=1-2,4-5",
        "bytes=+1-3",
        "bytes=1- 3",
        "bytes=" + "9" * 100 + "-",
    )
    for ranges in [[value] for value in malformed] + [["bytes=1-2", "bytes=4-5"]]:
        status, headers, body = request(
            delivery, "media", [("Range", x) for x in ranges]
        )
        assert (status, headers["Content-Range"], body) == (416, "bytes */10", b"")
    assert request(delivery, "media")[::2] == (200, CONTENT)
