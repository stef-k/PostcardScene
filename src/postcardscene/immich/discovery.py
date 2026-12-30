"""One interactive traversal, scoped to the current connection and login."""

import json
import secrets
import time

from postcardscene.connections.records import Fault

from .api import albums, page, search
from .selection import identity


def discover(client, query, account):
    if query["albums"]:
        rows = albums(client._read("albums"))
        return dict(
            reason="ok",
            items=[dict(name=n, id=k, shared=s) for n, k, s in rows],
            cursor=None,
        )
    album = query["album"]
    title = ""
    if album:
        details = client._read("albums/" + identity(album))
        if identity(details["id"]) != album:
            raise ValueError
        name = details.get("albumName")
        if isinstance(name, str):
            title = "".join(c for c in name if c.isprintable())[:255]
    data = client._read("search/metadata", search(album=album, cursor=query["cursor"]))
    assets, cursor = page(data)
    labels = {row["id"]: row.get("originalFileName") for row in data["assets"]["items"]}
    items = []
    for asset in assets:
        if not album and asset.owner != account:
            continue
        name = labels[asset.id]
        if not isinstance(name, str):
            raise ValueError
        items.append(
            dict(
                id=asset.id,
                name="".join(c for c in name if c.isprintable()),
                kind=asset.kind if asset.kind in ("IMAGE", "VIDEO") else "unsupported",
                available=asset.visible and asset.width > 0,
                width=asset.width,
                height=asset.height,
                directory=asset.directory if not album and asset.visible else None,
                date=asset.captured.isoformat() if asset.captured else None,
            )
        )
    return dict(
        reason="ok",
        items=items,
        albumName=title,
        cursor=cursor,
        withdrawn=[a.id for a in assets if not a.visible],
    )


class Browse:
    def __init__(self, saved, owner, epoch, kind, album):
        if kind not in ("albums", "assets") or (album and kind != "assets"):
            raise Fault("configuration")
        self.saved = saved
        self.owner = owner
        self.epoch = epoch
        self.query = dict(
            albums=kind == "albums",
            album=identity(album) if album else None,
            cursor=None,
        )
        self.token = secrets.token_hex(16)
        self.history = []
        self.page = 0
        self.expires = 0
        self.rows = []
        self.next = None
        self.start = 0
        self.cursors = [None]

    def move(self, op):
        if op == "next" and self.offset < len(self.rows):
            self.history.append((self.page, self.start))
            return self.show(self.offset)
        if op == "next" and self.next is not None:
            self.history.append((self.page, self.start))
            self.cursors.append(self.next)
            self.page += 1
            self.start = 0
        elif op == "back" and self.history:
            prior, self.start = self.history.pop()
            if prior == self.page:
                return self.show(self.start)
            self.page = prior
            self.cursors.pop()
        else:
            raise Fault("expired")
        self.query["cursor"] = self.cursors[-1]
        return None

    def receive(self, result):
        self.title = result.get("albumName", "")
        self.rows = result["items"]
        self.next = result["cursor"]
        if self.next is not None and self.next in self.cursors:
            raise Fault("invalid")
        return self.show(self.start)

    def show(self, start):
        self.expires = time.monotonic() + 30
        self.start = start
        self.offset = start
        items = []
        self.handles = {}
        size = 512 + len(json.dumps(self.title, ensure_ascii=False).encode())
        for row in self.rows[start : start + 24]:
            if row.get("available") and row["kind"] in ("VIDEO", "IMAGE"):
                handle = secrets.token_hex(16)
                self.handles[handle] = row
                row = row | dict(thumbnail=handle)
            length = len(json.dumps(row, ensure_ascii=False).encode()) + 2
            if not items and size + length > 16384:
                raise Fault("size")
            if size + length > 16384:
                break
            size += length
            items.append(row)
            self.offset += 1
        more = self.offset < len(self.rows) or self.next is not None
        limited = not self.query["albums"] and len(self.history) >= 31
        return dict(
            items=items,
            session=self.token,
            page=len(self.history) + 1,
            albumName=self.title,
            back=bool(self.history),
            more=more and not limited,
            limited=more and limited,
        )


def begin(runtime, saved, fields, epoch):
    if runtime.test or "" in runtime.jobs:
        raise Fault("busy")
    if not saved or not saved.enabled or saved.config.get("kind") != "immich":
        raise Fault("disabled")
    saved.authorize(runtime.grants)
    token = saved.secret()
    action = fields["direction"]
    if action == "start":
        state = Browse(saved, fields["owner"], epoch, fields["view"], fields["album"])
    else:
        state = runtime.browse
        if (
            not state
            or state.token != fields["session"]
            or state.expires <= time.monotonic()
            or (state.owner, state.saved, state.epoch)
            != (fields["owner"], saved, epoch)
        ):
            raise Fault("expired")
        if action == "thumbnail":
            from .samples import begin as start_thumbnail

            return start_thumbnail(runtime, saved, fields, state, token)
        reply = state.move(action)
        if reply:
            return reply
    runtime.browse = None
    reply = runtime.start_test(
        saved,
        fields,
        saved.config | dict(discovery=state.query),
        saved.approved,
        token,
        epoch,
    )
    runtime.test["discovery"] = state
    return reply
