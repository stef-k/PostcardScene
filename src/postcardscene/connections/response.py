"""Normalize GitLab responses before crossing the worker boundary."""

import json
import math
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

MAX = 2**63 - 1
LIMIT = 1024**2


class Oversize(ValueError):
    pass


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def parse(data):
    text = data.decode("utf8")
    depth = 0
    quoted = escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted:
            depth += (char in "[{") - (char in "]}")
            if depth > 32:
                raise ValueError
    return json.loads(
        text, object_pairs_hook=unique, parse_float=finite, parse_constant=finite
    )


def issue(data):
    rows = parse(data)
    if rows == []:
        return None
    if isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
        iid = rows[0].get("iid")
        if type(iid) is int and 0 < iid <= MAX:
            return iid
    raise ValueError


def body(raw, limit=LIMIT):
    headers = raw.headers
    length = headers.get("Content-Length")
    coding = headers.get("Transfer-Encoding")
    if headers.get("Content-Encoding", "identity").lower() != "identity":
        raise ValueError
    if coding is not None:
        if coding.lower() != "chunked" or length is not None:
            raise ValueError
    elif not length or not re.fullmatch("[0-9]+", length):
        raise ValueError
    elif int(length) > limit:
        raise Oversize
    data = raw.read(limit + 1, decode_content=False)
    if len(data) > limit:
        raise Oversize
    if length and len(data) != int(length):
        raise ValueError
    return data


def delay(value):
    try:
        if re.fullmatch("[0-9]+", value):
            return min(MAX, int(value.lstrip("0")[:20] or "0"))
        return max(
            0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
        )
    except (ValueError, TypeError, OverflowError):
        return 0


def result(response, c=None, start=None):
    status = response.status_code
    if status == 200:
        if not re.fullmatch(
            r'application/json(?:\s*;\s*charset=(?:utf-8|"utf-8"))?',
            response.headers.get("Content-Type", ""),
            re.I,
        ):
            return dict(reason="type")
        if c:
            import time

            from .forecast import normalize

            data = parse(body(response.raw))
            return dict(reason="ok", **normalize(data, c, start, time.time()))
        return dict(reason="ok", iid=issue(body(response.raw)))
    if status in (429, 503):
        return dict(
            reason="limit" if status == 429 else "server",
            delay=delay(response.headers.get("Retry-After", "")),
        )
    if status in (401, 403):
        return dict(reason="auth")
    if c:
        return dict(
            reason="place"
            if status == 400
            else "redirect"
            if 300 <= status < 400
            else "server"
            if 500 <= status < 600
            else "http"
        )
    if status == 404:
        return dict(reason="hidden")
    if 300 <= status < 400:
        return dict(reason="redirect")
    return dict(reason="server" if 500 <= status < 600 else "http")
