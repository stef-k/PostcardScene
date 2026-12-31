"""One interactive traversal, scoped to the current connection and login."""

import json
import secrets
import time
from copy import copy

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
        self.last_move = None
        self.history = []
        self.page = 0
        self.expires = 0
        self.rows = []
        self.next = None
        self.start = 0
        self.cursors = [None]

    def stage(self):
        # Rows and single-use handles stay on the confirmed page until show replaces them.
        pending = copy(self)
        pending.query = self.query.copy()
        pending.history = self.history.copy()
        pending.cursors = self.cursors.copy()
        return pending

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
        if not self.expires:
            self.expires = time.monotonic() + 30
        self.token = secrets.token_hex(16)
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


def current_page(runtime, saved, fields, epoch):
    page = runtime.browse
    direction = fields["direction"]
    move = fields["session"], direction.removeprefix("retry-")
    retry = direction in ("retry-next", "retry-back")
    if (
        not isinstance(page, Browse)
        or page.expires <= time.monotonic()
        or (page.owner, page.saved, page.epoch) != (fields["owner"], saved, epoch)
        or (page.token != fields["session"] and not (retry and page.last_move == move))
    ):
        raise Fault("expired")
    # A dropped start or cancel reply can strand this page's own worker.
    test = runtime.test
    if (
        test
        and retry
        and (
            test.get("sample") is page
            or (test.get("previous") is page and test["discovery"].last_move == move)
        )
    ):
        runtime.cancel_test()
    return page


def begin(runtime, saved, fields, epoch):
    if not saved or not saved.enabled or saved.config.get("kind") != "immich":
        raise Fault("disabled")
    saved.authorize(runtime.grants)
    token = saved.secret()
    action = fields["direction"]
    previous = (
        None if action == "start" else current_page(runtime, saved, fields, epoch)
    )
    if runtime.test or "" in runtime.jobs:
        raise Fault("busy")
    if previous is None:
        state = Browse(saved, fields["owner"], epoch, fields["view"], fields["album"])
    elif action == "thumbnail":
        from .samples import begin as start_thumbnail

        previous.last_move = None
        return start_thumbnail(runtime, saved, fields, previous, token)
    else:
        state = previous.stage()
        # A lost successful response needs a fresh read of the same cursor,
        # without pushing or popping the history a second time.
        if previous.token == fields["session"]:
            previous.last_move = None
            direction = action.removeprefix("retry-")
            state.last_move = previous.token, direction
            reply = state.move(direction)
            if reply:
                runtime.browse = state
                return reply
    reply = runtime.start_test(
        saved,
        fields,
        saved.config | dict(discovery=state.query),
        saved.approved,
        token,
        epoch,
    )
    runtime.browse = previous
    runtime.test.update(discovery=state, previous=previous)
    return reply


def complete(runtime, test):
    state, previous, result = test["discovery"], test["previous"], test["result"]
    if result["reason"] != "ok":
        if runtime.browse is previous and previous is not None:
            if previous.expires <= time.monotonic():
                raise Fault("expired")
            if result["reason"] in {"server", "network", "timeout", "dns", "limit"}:
                return result | dict(retry=True)
            runtime.browse = None
        return result
    if runtime.browse is not previous or (
        previous and previous.expires <= time.monotonic()
    ):
        raise Fault("expired")
    state.saved.authorize(runtime.grants)
    reply = state.receive(result)
    runtime.browse = state
    return reply
