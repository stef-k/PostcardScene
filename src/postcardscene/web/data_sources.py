"""Authenticated Source setup. Only field definitions cross the Save boundary."""

import json
import secrets

from flask import request
from sqlalchemy import select

from postcardscene import domain
from postcardscene.connections import data, files, ipc, records
from postcardscene.connections.records import Fault
from postcardscene.connections.response import unique


def options(db):
    result = []
    for source in db.scalars(
        select(domain.Source).where(domain.Source.kind.in_(data.KINDS))
    ):
        try:
            saved = records.data_source(db, source, source.kind)
        except Fault:
            continue
        result.append(
            dict(
                name=source.name,
                key=saved.instance + saved.revision,
                web=False,
                panel="headlines" if source.kind == "feed" else "mapped_value",
                fields=[
                    dict(id=f["id"], label=f["label"])
                    for f in saved.config.get("fields", [])
                ],
            )
        )
    return result


def mappings(raw, old):
    fields = json.loads(raw["definitions"], object_pairs_hook=unique)
    prior = {f["id"]: f for f in old.config["fields"]} if old else {}
    for field in fields:
        if field["id"] is None:
            field["id"] = secrets.token_hex(16)
        else:
            previous = prior[field["id"]]
            if field["type"] != previous["type"]:
                raise Fault("mapping")
            if (
                any(field[k] != previous[k] for k in ("path", "parents"))
                and raw.get("repair") != "yes"
            ):
                raise Fault("repair")
    return fields


def submit(op, old, owner, identity, mutate):
    raw = request.form
    kind = raw.get("provider")
    if (
        op not in ("save", "test")
        or kind not in data.KINDS
        or old
        and old.config.get("kind") != kind
    ):
        raise Fault("configuration")
    try:
        base, path = data.endpoint(raw.get("origin", ""))
    except ValueError:
        raise Fault("endpoint") from None
    if (
        not raw.get("minutes", "").isascii()
        or not raw["minutes"].isdigit()
        or len(raw["minutes"]) > 4
    ):
        raise Fault("minutes")
    if not raw.get("credit", "").strip():
        raise Fault("credit")
    if (
        old
        and old.config["auth"] == "token"
        and raw.get("auth") == "anonymous"
        and raw.get("clear") != "yes"
    ):
        raise Fault("clear")
    try:
        c = dict(
            kind=kind,
            version=1,
            origin=base,
            path=path,
            minutes=int(raw["minutes"]),
            credit=raw["credit"],
            network=raw["network"],
            auth=raw["auth"],
        )
        if kind == "feed":
            c.update(days=int(raw["days"]), limit=int(raw["limit"]))
        else:
            c["fields"] = mappings(raw, old) if op == "save" else []
        token = raw.get("token", "").encode()
        if token:
            records.validate_token(token)
            data.headers(c, token)
        if op == "test":
            records.validate(c, files.available(), testing=True)
            if old:
                old.authorize(files.available())
            return ipc.call("test", token, owner=owner, config=c, **identity)
        if raw.get("permission") != "yes":
            raise Fault("rights")
        draft = records.prepare(
            old,
            raw["name"],
            "enabled" in raw,
            c,
            token,
            clear=raw.get("clear") == "yes",
            confirmed=raw.get("review") == "yes",
        )
        if draft.approved and raw.get("addresses") != " ".join(draft.approved):
            raise Fault("approval")
        return mutate(old, draft) | dict(
            binding=draft.instance + draft.revision if draft.enabled else ""
        )
    except (Fault, domain.DomainError):
        raise
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise Fault("mapping") from None
