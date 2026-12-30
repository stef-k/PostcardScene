"""Fixed Immich metadata operations inside the killable connection worker."""

import json
import re
import time
from contextlib import closing, contextmanager
from dataclasses import replace

import requests

from postcardscene.connections.destination import destination, origin
from postcardscene.connections.response import Oversize, body, delay, parse

from .selection import Asset, identity


class Denied(ValueError):
    def __init__(self, reason, wait=0):
        self.result = dict(reason=reason, delay=wait)


def require_unchanged(before, after):
    """Reject inconsistent reads without treating a move as global revocation."""
    if before != after:
        if replace(before, path=after.path) == after:
            raise Denied("invalid")
        raise Denied("changed")


def search(album=None, asset=None, cursor=None, *, library=...):
    filters = {}
    if album is not None:
        filters["albumIds"] = {"any": [identity(album)]}
    if asset is not None:
        filters["id"] = {"eq": identity(asset)}
    if library is not ...:
        if album is not None:
            raise ValueError("scope")
        filters["libraryId"] = {"eq": None if library is None else identity(library)}
    payload = dict(
        filter=filters, size=100, withStacked=True, withExif=False, withPeople=False
    )
    if cursor is not None:
        if not isinstance(cursor, str) or not 1 <= len(cursor.encode()) <= 1024:
            raise ValueError("cursor")
        payload["cursor"] = cursor
    data = json.dumps(payload, separators=(",", ":")).encode()
    if len(data) > 16384:
        raise Oversize
    return data


def page(data):
    assets = data["assets"]
    rows, cursor = assets["items"], assets["nextCursor"]
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("page")
    if cursor is not None:
        if not isinstance(cursor, str) or not 1 <= len(cursor.encode()) <= 1024:
            raise ValueError("cursor")
    items = {}
    for row in rows:
        asset = Asset.read(row)
        if items.setdefault(asset.id, asset) != asset:
            raise ValueError("conflict")
    return tuple(items.values()), cursor


def albums(rows):
    if not isinstance(rows, list):
        raise ValueError("albums")
    if len(rows) > 4096:
        raise Oversize
    result = {}
    for row in rows:
        key = identity(row["id"])
        name = row["albumName"]
        shared = row["shared"]
        if not isinstance(name, str) or type(shared) is not bool or key in result:
            raise ValueError("album")
        result[key] = ("".join(c for c in name if c.isprintable()), key, shared)
    return sorted(result.values())


def require_version(data):
    numbers = tuple(data[k] for k in ("major", "minor", "patch"))
    if (
        numbers != (4, 0, 1)
        or any(type(n) is not int for n in numbers)
        or data["prerelease"] is not None
    ):
        raise Denied("version")


def permissions(data, originals):
    grants = data["permissions"]
    if not isinstance(grants, list) or not all(isinstance(p, str) for p in grants):
        raise ValueError("permissions")
    required = {"asset.read", "asset.view", "album.read", "user.read"}
    if originals:
        required.add("asset.download")
    if not required.issubset(grants) and "all" not in grants:
        raise Denied("permissions")
    return bool(set(grants) - required)


class Client:
    def __init__(self, config, approved, deadline):
        self.target = origin(config["origin"])
        self.approved = approved
        self.deadline = deadline
        self.connected = None
        self.exact = None
        self.headers = {
            "Accept-Encoding": "identity",
            "Connection": "close",
            "Accept": "application/json",
        }

    @contextmanager
    def _response(self, path, payload=None, extra=None):
        from postcardscene.connections.fetch import CA, Pinned

        headers = self.headers | (extra or {})
        if payload is not None:
            headers["Content-Type"] = "application/json"
        request = requests.Request(
            "GET" if payload is None else "POST",
            self.target.url + "/api/" + path,
            headers=headers,
            data=payload,
        ).prepare()
        address = destination(self.target, self.approved)
        timeout = min(3, self.deadline - time.monotonic())
        if timeout <= 0:
            raise TimeoutError
        with (
            closing(Pinned(address, self.connected)) as adapter,
            adapter.send(request, stream=True, verify=CA, timeout=timeout) as response,
        ):
            status = response.status_code
            if status in (401, 403):
                raise Denied("auth")
            if status in (429, 503):
                raise Denied(
                    "limit" if status == 429 else "server",
                    delay(response.headers.get("Retry-After", "")),
                )
            yield response

    def _read(self, path, payload=None):
        with self._response(path, payload) as response:
            status = response.status_code
            if status in (400, 404) and path == "search/metadata":
                raise Denied("query")
            if status == 404 and path.startswith("albums/"):
                raise Denied("query")
            if status == 404:
                raise Denied("missing" if path.startswith("assets/") else "server")
            if status != 200:
                raise Denied("redirect" if 300 <= status < 400 else "server")
            if not re.fullmatch(
                r'application/json(?:\s*;\s*charset=(?:utf-8|"utf-8"))?',
                response.headers.get("Content-Type", ""),
                re.I,
            ):
                raise Denied("type")
            return parse(body(response.raw, 4194304 if path == "albums" else 1048576))

    def withdraw(self, asset, album=..., *, started):
        event = (
            ("missing", asset, None) if album is ... else ("membership", asset, album)
        )
        self.report(event)

    def member(self, selection, asset_id, account):
        if selection.picks:
            album = dict(selection.picks)[asset_id]
        else:
            album = selection.album
        self.exact = (asset_id, album)
        rows, cursor = page(self._read("search/metadata", search(album, asset_id)))
        if not rows and cursor is None:
            raise Denied("membership")
        if cursor is not None or len(rows) != 1 or rows[0].id != asset_id:
            raise Denied("invalid")
        found = rows[0]
        if not found.visible:
            raise Denied("missing")
        asset = Asset.read(self._read("assets/" + identity(asset_id)))
        if asset.id != asset_id:
            raise Denied("invalid")
        if not asset.visible:
            raise Denied("missing")
        if album is None and asset.owner != account:
            raise Denied("membership")
        if asset.kind != selection.kind or not asset.width:
            raise Denied("changed")
        if not selection.matches(asset, account, album):
            raise Denied("scope" if selection.scope else "membership")
        # A conflicting search row cannot prove loss across other grants.
        if found != asset:
            if (
                selection.scope
                and found.path != asset.path
                and not selection.matches(found, account)
            ):
                raise Denied("scope")
            raise Denied("invalid")
        return asset

    def verify(self, token, config):
        require_version(self._read("server/version"))
        self.headers["x-api-key"] = token
        excess = permissions(self._read("api-keys/me"), config["originals"])
        account = identity(self._read("users/me")["id"])
        if config["account"] and config["account"] != account:
            raise Denied("account")
        return account, excess


def check(config, approved, token, deadline, report=None):
    client = Client(config, approved, deadline)
    try:
        if "continuation" in config:
            # Constructed only by the active traversal after its version and identity turn.
            client.headers["x-api-key"] = token
            data = client._read(
                "search/metadata", json.dumps(config["continuation"]).encode()
            )
            _, cursor = page(data)
            keep = (
                "id",
                "ownerId",
                "type",
                "width",
                "height",
                "updatedAt",
                "fileCreatedAt",
                "isEdited",
                "visibility",
                "isArchived",
                "isTrashed",
                "isOffline",
                "originalPath",
                "libraryId",
            )
            rows = [
                {k: row[k] for k in keep if k in row} for row in data["assets"]["items"]
            ]
            return dict(reason="ok", assets=dict(items=rows, nextCursor=cursor))
        account, excess = client.verify(token, config)
        if "preview" in config:
            from .preview import fetch

            events = []
            client.report = report or events.append
            try:
                result = fetch(client, config["preview"], account)
            except Denied as error:
                if events:
                    error.result["losses"] = events
                raise
            if events:
                result["losses"] = events
            return result
        if "thumbnail" in config:
            from .samples import fetch

            return fetch(client, config["thumbnail"], account)
        if "discovery" in config:
            from .discovery import discover

            return discover(client, config["discovery"], account)
        result = dict(reason="ok", account=account, excess=excess)
        if config["browse"]:
            try:
                result["albums"] = len(albums(client._read("albums")))
            except Oversize:
                result["albums"] = None
            assets, cursor = page(client._read("search/metadata", search()))
            result["library"] = any(a.owner == account and a.visible for a in assets)
            result["more"] = cursor is not None
        return result
    except Denied as error:
        if client.exact:
            error.result["exact"] = client.exact
        return error.result
    except (TypeError, KeyError, AttributeError, OverflowError):
        return dict(reason="invalid")
