"""Validate the XML envelope before normalizing titles in document order."""

import calendar
import hashlib
import io
from html.parser import HTMLParser
from xml.parsers import expat

from .mappings import text
from .response import Oversize

ATOM = "http://www.w3.org/2005/Atom "


def refuse(*args):
    raise ValueError


def envelope(data):
    parser = expat.ParserCreate("UTF-8", " ")
    stack = []
    channels = items = count = 0

    def start(name, attrs):
        nonlocal channels, items, count
        count += 1
        if (
            not stack
            and name != ATOM + "feed"
            and not (name == "rss" and attrs.get("version") == "2.0")
        ):
            raise ValueError
        channels += stack == ["rss"] and name == "channel"
        items += (stack == ["rss", "channel"] and name == "item") or (
            stack == [ATOM + "feed"] and name == ATOM + "entry"
        )
        stack.append(name)
        if len(stack) > 32 or count > 20000 or items > 500:
            raise Oversize

    def declaration(version, encoding, standalone):
        if encoding and encoding.lower() != "utf-8":
            raise ValueError

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda name: stack.pop()
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = (
        parser.ExternalEntityRefHandler
    ) = refuse
    parser.XmlDeclHandler = declaration
    data.decode("utf-8")
    if b"\0" in data:
        raise ValueError
    try:
        parser.Parse(data, True)
    except expat.ExpatError:
        raise ValueError from None
    return channels, items


class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.hidden = True

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def title_of(entry):
    value = entry.get("title", "")
    if entry.get("title_detail", {}).get("type") in (
        "text/html",
        "application/xhtml+xml",
    ):
        parser = Visible()
        parser.feed(value)
        parser.close()
        value = " ".join(parser.parts)
    return text(value, 256)


def headlines(data, c, utc):
    import feedparser

    channels, items = envelope(data)
    doc = feedparser.parse(
        io.BytesIO(data), resolve_relative_uris=False, sanitize_html=True
    )
    if (
        doc.bozo
        or doc.version not in ("rss20", "atom10")
        or (doc.version == "rss20" and channels != 1)
        or len(doc.entries) != items
    ):
        raise ValueError
    result = dict(titles=[], future=None, missing=0, expired=0, invalid=0)
    seen = set()
    for entry in doc.entries:
        try:
            title = title_of(entry)
        except ValueError:
            result["invalid"] += 1
            continue
        stamp = entry.get("published_parsed") or entry.get("updated_parsed")
        date = calendar.timegm(stamp) if stamp else None
        if date is not None and date > utc:
            result["future"] = min(date, result["future"] or date)
            continue
        if c["days"] and date is None:
            result["missing"] += 1
            continue
        if c["days"] and utc - date >= 86400 * c["days"]:
            result["expired"] += 1
            continue
        key = next(
            ((k, entry[k].strip()) for k in ("id", "link") if entry.get(k, "").strip()),
            ("title", title),
        )
        key = hashlib.sha256((key[0] + "\0" + key[1]).encode()).digest()
        if key not in seen and len(result["titles"]) < c["limit"]:
            seen.add(key)
            result["titles"].append(dict(title=title, date=date))
    if items and items == result["invalid"]:
        raise ValueError
    return result
