"""Ordered utility settings. A Source revision is resolved anew for each read."""

import re
import secrets
import unicodedata

from sqlalchemy import delete, select

from .connections import records
from .connections.records import Component, Fault, UtilitySettings
from .domain import Source
from .rich_scenes import fields, weather_options

DEFAULT = [{"kind": "clock"}, {"kind": "date"}]


def validate(rows):
    if not isinstance(rows, list) or len(rows) > 4:
        raise Fault("configuration")
    seen = set()
    for row in rows:
        kind = row.get("kind") if isinstance(row, dict) else None
        identity = kind
        if kind in ("weather", "feed", "mapped"):
            fields(row, "kind binding options")
            if kind == "weather":
                weather_options(row["options"])
            elif kind == "feed":
                fields(row["options"], "")
            else:
                fields(row["options"], "mapping")
                if not isinstance(row["options"]["mapping"], str) or not re.fullmatch(
                    "[a-f0-9]{32}", row["options"]["mapping"]
                ):
                    raise Fault("configuration")
            key = row["binding"]
            if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{96}", key):
                raise Fault("conflict")
            identity = (key[:64], row["options"].get("mapping"))
        elif kind in ("clock", "date"):
            fields(row, "kind")
        else:
            raise Fault("configuration")
        if identity in seen:
            raise Fault("configuration")
        seen.add(identity)


def replace(db, revision, rows):
    setting = db.get(UtilitySettings, 1)
    if not setting or setting.revision != revision:
        raise Fault("conflict")
    validate(rows)
    components = []
    for i, row in enumerate(rows):
        component = Component(
            position=i, kind=row["kind"], options=row.get("options", {})
        )
        if key := row.get("binding"):
            source, _, _ = records.current(db, key[:64], key[64:])
            component.mapping_id = component.options.get("mapping")
            saved = (
                records.weather_source(db, source)
                if row["kind"] == "weather"
                else records.data_source(
                    db,
                    source,
                    "mapped_json" if row["kind"] == "mapped" else "feed",
                    component.mapping_id,
                )
            )
            if component.mapping_id:
                component.options = {}
            saved.secret()
            component.source_id = source.id
            component.instance = saved.instance
        components.append(component)
    db.execute(delete(Component))
    db.add_all(components)
    setting.revision = secrets.token_hex(16)
    db.flush()


def identity(source):
    """Supply comparison keys with full Unicode folding, even on review hold."""
    p = source.configuration["place"]

    def variant(region):
        text = ", ".join(filter(None, [p["name"], region, p["country_code"]]))
        return [text, " ".join(unicodedata.normalize("NFKC", text).casefold().split())]

    return dict(
        base=variant(None),
        region=variant(p["admin1"]),
        geo=str(p["id"]),
        code=source.instance,
    )


def describe(db, source):
    item = dict(name=source.name, identity=None, binding="")
    try:
        item["identity"] = identity(source)
        saved = records.weather_source(db, source)
        item["binding"] = saved.instance + saved.revision
    except Fault as error:
        item["error"] = str(error)
    except (TypeError, KeyError):
        item["error"] = "configuration"
    return item


def snapshot(db):
    setting = db.get(UtilitySettings, 1)
    if not setting or not re.fullmatch("[0-9a-f]{32}", setting.revision):
        raise Fault("configuration")
    rows = []
    for i, c in enumerate(db.scalars(select(Component).order_by(Component.position))):
        if i != c.position or i >= 4:
            raise Fault("configuration")
        row = dict(kind=c.kind)
        if c.kind in ("feed", "mapped"):
            source = db.get(Source, c.source_id)
            row.update(
                options=dict(mapping=c.mapping_id) if c.kind == "mapped" else {},
                binding="",
                name="Missing Source",
            )
            try:
                if not source or source.instance != c.instance or c.options != {}:
                    raise Fault("conflict")
                row["name"] = source.name
                saved = records.data_source(
                    db,
                    source,
                    "mapped_json" if c.kind == "mapped" else "feed",
                    c.mapping_id,
                )
                row["binding"] = saved.instance + saved.revision
            except Fault as error:
                row["error"] = str(error)
        elif c.kind == "weather":
            source = db.get(Source, c.source_id)
            if source and source.instance == c.instance and source.kind == "weather":
                row.update(describe(db, source))
            else:
                row.update(
                    name="Missing Source", binding="", identity=None, error="conflict"
                )
            row["options"] = c.options
            try:
                weather_options(c.options)
            except ValueError:
                row.update(binding="", error="configuration", options=None)
        elif c.kind not in ("clock", "date") or row in rows or c.options != {}:
            raise Fault("configuration")
        rows.append(row)
    return dict(revision=setting.revision, rows=rows)
