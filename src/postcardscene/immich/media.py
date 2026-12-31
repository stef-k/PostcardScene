"""Private upstream representation checks for a verified Immich session."""

import re
import time
from dataclasses import dataclass, field
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from postcardscene.connections.response import Oversize, body

from .api import Denied
from .selection import identity


@dataclass(frozen=True)
class Still:
    mime: str
    width: int
    height: int
    rendition: str
    data: bytes = field(repr=False)

    @property
    def reduced(self):
        return self.rendition in ("thumbnail", "preview")


def still(response, size, capacity, rendition):
    limit, pixels = {"thumbnail": (1, 1), "preview": (8, 4), "display": (32, 24)}[size]
    raw = body(response.raw, min(limit << 20, capacity))
    mime = response.headers.get("Content-Type", "").lower()
    try:
        with Image.open(BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as image:
            if Image.MIME.get(image.format) != mime or getattr(
                image, "is_animated", False
            ):
                raise Denied("invalid")
            if image.width * image.height > pixels * 1000000:
                raise Oversize
            w, h = image.size
            # PNG plugin getexif loads pixels and invalidates verify().
            if Image.Image.getexif(image).get(274) in (5, 6, 7, 8):
                w, h = h, w
            if size == "display":
                image.verify()
                return Still(mime, w, h, rendition, raw)
            image.thumbnail((320, 320))
            oriented = ImageOps.exif_transpose(image).convert("RGB")
            out = BytesIO()
            oriented.info.clear()
            oriented.save(out, "JPEG", quality=85)
            if out.tell() > 1 << 20:
                raise Oversize
            return Still("image/jpeg", *oriented.size, rendition, out.getvalue())
    except (UnidentifiedImageError, Image.DecompressionBombError):
        raise Oversize from None


def photo(client, asset, originals=False, *, size="display", capacity=32 << 20):
    base = "assets/" + identity(asset.id)
    if size == "display" and asset.kind != "IMAGE":
        raise Denied("type")
    rendition = "fullsize" if size == "display" else size
    while True:
        path = (
            base + "/original"
            if rendition == "original"
            else base + "/thumbnail?size=" + rendition
        )
        if asset.edited is not False:
            path += "&edited=true"
        with client._response(
            path, extra={"Accept": "image/jpeg,image/png,image/webp"}
        ) as response:
            if 300 <= response.status_code < 400 and rendition == "fullsize":
                rendition = (
                    "original" if originals and asset.edited is False else "preview"
                )
                continue
            if response.status_code != 200:
                raise Denied("missing" if response.status_code == 404 else "http")
            try:
                result = still(response, size, capacity, rendition)
            except Oversize:
                if size != "display" or rendition == "preview":
                    raise
                rendition = "preview"
                continue
            if time.monotonic() >= client.deadline:
                raise TimeoutError
            return result


@dataclass(frozen=True)
class Video:
    total: int
    mime: str
    etag: str | None
    modified: str | None

    @classmethod
    def inspect(cls, response, start, end):
        if response.status_code == 404:
            raise Denied("missing")
        h = response.headers
        match = re.fullmatch(
            r"bytes (\d{1,19})-(\d{1,19})/(\d{1,19})",
            h.get("Content-Range", ""),
            re.ASCII,
        )
        if response.status_code != 206 or not match:
            raise Denied("range")
        first, last, total = map(int, match.groups())
        mime = h.get("Content-Type")
        if (
            (first, last) != (start, end)
            or not 0 <= start <= end < total < 2**63
            or mime not in ("video/mp4", "video/webm")
            or h.get("Content-Length") != str(end - start + 1)
            or "Transfer-Encoding" in h
            or h.get("Content-Encoding", "identity").lower() != "identity"
        ):
            raise Denied("range")
        return cls(total, mime, h.get("ETag"), h.get("Last-Modified"))

    def stream(self, client, asset, start, end):
        if not 0 <= start <= end < self.total:
            raise Denied("range")
        headers = {"Range": f"bytes={start}-{end}", "Accept": self.mime}
        if self.etag and re.fullmatch(r'"[!#-~]*"', self.etag):
            headers["If-Range"] = self.etag
        with client._response(video_path(asset), extra=headers) as response:
            if self.inspect(response, start, end) != self:
                raise Denied("changed")
            remaining = end - start + 1
            while remaining:
                chunk = response.raw.read1(min(65536, remaining), decode_content=False)
                if not chunk:
                    raise Denied("interrupted")
                remaining -= len(chunk)
                yield chunk


def video_path(asset):
    if asset.kind != "VIDEO":
        raise Denied("type")
    return "assets/" + identity(asset.id) + "/video/playback"


def probe(client, asset):
    with client._response(
        video_path(asset),
        extra={"Range": "bytes=0-0", "Accept": "video/mp4,video/webm"},
    ) as response:
        result = Video.inspect(response, 0, 0)
        if len(response.raw.read(1, decode_content=False)) != 1:
            raise Denied("interrupted")
        return result
