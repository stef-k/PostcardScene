"""One private Scene route per validated placement. No provider details reach HTML."""

import logging
from dataclasses import dataclass
from time import monotonic

from postcardscene.connections import files
from postcardscene.video_frame_server import _byte_range

from .api import Client, Denied
from .media import photo, probe


@dataclass(frozen=True, repr=False)
class Grant:
    saved: object
    item: object
    asset_id: str
    generation: int
    expires: float

    @property
    def identity(self):
        return self.item.instance, self.asset_id

    def open(self, end):
        self.saved.authorize(files.available())
        client = Client(self.saved.config, self.saved.approved, min(end, self.expires))
        account, _ = client.verify(self.saved.secret(), self.saved.config)
        return client, client.member(self.item, self.asset_id, account)


@dataclass(repr=False)
class Movie:
    grant: Grant
    asset: object
    video: object
    lease: object

    @property
    def expires(self):
        return min(self.grant.expires, self.lease.value)

    def serve(self, request):
        size = self.video.total
        ranges = request.headers.get_all("Range", [])
        try:
            start, end = _byte_range(ranges, size)
        except ValueError:
            request._headers(
                416, Accept_Ranges="bytes", Content_Range=f"bytes */{size}"
            )
            return
        if monotonic() >= self.expires:
            request._headers(404)
            return
        extra = {"Content_Range": f"bytes {start}-{end}/{size}"} if ranges else {}
        if request.command == "HEAD":
            request._headers(
                206 if ranges else 200,
                end - start + 1,
                self.video.mime,
                Accept_Ranges="bytes",
                **extra,
            )
            return
        client, asset = self.grant.open(min(self.expires, monotonic() + 10))
        if asset != self.asset:
            raise Denied("changed")
        stream = self.video.stream(client, asset, start, end)
        try:
            first = next(stream)
            if monotonic() >= client.deadline:
                raise TimeoutError
            request._headers(
                206 if ranges else 200,
                end - start + 1,
                self.video.mime,
                Accept_Ranges="bytes",
                **extra,
            )
            request.wfile.write(first)
            for data in stream:
                if monotonic() >= self.expires:
                    raise TimeoutError
                request.wfile.write(data)
        finally:
            stream.close()


def prepare(channel, grant, end, verify_only, capacity=32 << 20):
    """Run in a disposable process, with playback bytes retained here until claimed."""
    logging.disable(logging.CRITICAL)
    with channel:
        try:
            client, asset = grant.open(end)
            if verify_only:
                channel.send(asset)
                return
            if asset.kind == "VIDEO":
                channel.send((asset, probe(client, asset)))
                return
            image = photo(
                client, asset, grant.saved.config["originals"], capacity=capacity
            )
            if (
                client.member(grant.item, grant.asset_id, grant.saved.config["account"])
                != asset
            ):
                return
            channel.send(
                (asset, image.width, image.height, image.mime, len(image.data))
            )
            if channel.recv_bytes(4) == b"read":
                view = memoryview(image.data)
                for pos in range(0, len(view), 65536):
                    channel.send_bytes(view[pos : pos + 65536])
        except Denied as error:
            if verify_only:
                channel.send(error.result["reason"])
        except Exception:
            # Fail only this route, without carrying arbitrary provider diagnostics.
            return


@dataclass(frozen=True, repr=False)
class PhotoRoute:
    identity: tuple
    mime: str
    size_bytes: int
    display_width: int
    display_height: int
