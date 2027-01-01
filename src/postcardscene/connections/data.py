"""News and scalar HTTP policy shared by draft tests and saved reads."""

import re
import time
from email.utils import parsedate_to_datetime

from . import mappings
from .destination import origin
from .response import Oversize, body, result

KINDS = ("feed", "mapped_json")
XML = "application/rss+xml, application/atom+xml, application/xml, text/xml"
PART = r"[a-zA-Z0-9._~-]+"


def endpoint(url):
    match = re.fullmatch(r"https://([^/?]+)([^?]*)(?:\?(.*))?", url)
    if not match or len(url.encode()) > 2048:
        raise ValueError
    host, path, query = match.groups()
    base = origin("https://" + host).url
    path = path or "/"
    if not re.fullmatch(f"/(?:{PART}/)*({PART})?", path) or any(
        p in (".", "..") for p in path.split("/")
    ):
        raise ValueError
    if query is not None:
        names = set()
        for pair in query.split("&"):
            name, _, value = pair.partition("=")
            if (
                not re.fullmatch(PART, name)
                or not re.fullmatch(r"[a-zA-Z0-9._~,\-]+", value)
                or mappings.denied(name)
                or name.lower() in names
            ):
                raise ValueError
            names.add(name.lower())
        path += "?" + query
    if len(base + path) > 2048:
        raise ValueError
    return base, path


def validate(c, testing):
    feed = c["kind"] == "feed"
    keys = {"days", "limit"} if feed else {"fields"}
    if (
        set(c)
        != set("version kind origin path network minutes auth credit".split()) | keys
    ):
        raise ValueError
    if endpoint(c["origin"] + c["path"]) != (c["origin"], c["path"]):
        raise ValueError
    c["credit"] = mappings.text(c["credit"], 64)
    if feed:
        if (
            c["auth"] != "anonymous"
            or type(c["days"]) is not int
            or c["days"] not in (0, 1, 7, 30)
            or type(c["limit"]) is not int
            or not 1 <= c["limit"] <= 10
        ):
            raise ValueError
    elif not testing or c["fields"] != []:
        mappings.validate(c["fields"])
    if len(mappings.encoded(c)) > 16384:
        raise Oversize


def headers(c, token):
    h = {"Accept": XML if c["kind"] == "feed" else "application/json"}
    if token:
        if token in (c["origin"] + c["path"]).encode() or c["kind"] != "mapped_json":
            raise ValueError
        h["X-Api-Key"] = token
    for name, value in c.get("validators", {}).items():
        h["If-None-Match" if name == "ETag" else "If-Modified-Since"] = value
    return h


def validators(response, token):
    found = {}
    for name in ("ETag", "Last-Modified"):
        values = response.raw.headers.getlist(name)
        if token and any(token.decode() in value for value in values):
            raise ValueError
        if len(values) != 1 or not re.fullmatch("[ -~]{1,256}", values[0]):
            continue
        value = values[0]
        if name == "ETag":
            if not re.fullmatch(r'(?:W/)?"[!#-~]*"', value):
                continue
        else:
            try:
                parsedate_to_datetime(value)
            except (TypeError, ValueError, OverflowError):
                continue
        found[name] = value
    return found


def receive(response, c, token, report):
    status = response.status_code
    no_store = "no-store" in [
        s.strip().lower() for s in response.headers.get("Cache-Control", "").split(",")
    ]
    if status in (429, 503):
        reply = result(response)
        if report and reply["delay"]:
            report(reply["delay"])
        if no_store:
            reply["reason"] = "no_store"
        return reply
    if no_store:
        return dict(reason="no_store")
    if status not in (200, 304):
        return result(response)
    try:
        tags = validators(response, token)
    except ValueError:
        return dict(reason="invalid", reset=True)
    if status == 304:
        sent = c.get("validators")
        if (
            not sent
            or any(k in sent and sent[k] != v for k, v in tags.items())
            or response.raw.read(1, decode_content=False)
        ):
            return dict(reason="invalid", reset=True)
        return dict(reason="unchanged")
    feed = c["kind"] == "feed"
    mime = response.headers.get("Content-Type", "").lower()
    types = XML.split(", ") if feed else ["application/json"]
    if not any(
        re.fullmatch(re.escape(t) + r'(?:\s*;\s*charset=(?:utf-8|"utf-8"))?', mime)
        for t in types
    ):
        return dict(reason="type")
    raw = body(response.raw)
    try:
        if feed:
            from .headlines import headlines

            data = headlines(raw, c, time.time())
        else:
            data = mappings.mapped(raw, c, token)
    except Oversize:
        raise
    except Exception:
        return dict(reason="invalid")
    if len(mappings.encoded(data)) > 8192:
        raise Oversize
    if c.get("inspect"):
        return dict(reason="ok", sampled=time.time(), content=data)
    return dict(reason="ok", content=data, validators=tags)
