"""Authenticated Weather proposals. Only the runtime can search or test."""

import secrets

from flask import current_app, render_template, request, url_for
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import select

from postcardscene import domain as d
from postcardscene.connections import ipc, records
from postcardscene.connections import weather as w
from postcardscene.connections.records import Fault, UtilityWeather


def scope(owner, identity):
    import hashlib
    import json

    return hashlib.sha256(
        json.dumps([owner, identity["instance"], identity["revision"]]).encode()
    ).hexdigest()


def signer(owner, identity):
    return URLSafeTimedSerializer(
        current_app.secret_key,
        salt="weather-v1:" + scope(owner, identity),
    )


def page(db, saved, links, form, owner):
    from .sources import return_to_editor

    nonce = secrets.token_hex(16)
    choice = ""
    used = False
    demand = 0
    for s in db.scalars(
        select(d.Source).where(d.Source.kind == "weather", d.Source.enabled)
    ):
        if saved and s.instance == saved.instance:
            used = db.get(UtilityWeather, 1).source_id == s.id
            continue
        try:
            c = records.weather_source(db, s).config
            if w.PIRATE in c["providers"]:
                demand += 60 // c["minutes"]
        except Fault:
            continue
    if saved:
        choice = signer(owner + nonce, vars(saved)).dumps("saved")
    return render_template(
        "weather.html",
        form=form,
        saved=saved,
        links=links,
        nonce=nonce,
        choice=choice,
        used=used,
        demand=demand,
        back=return_to_editor(),
        names=w.NAMES,
    )


def proposal(raw, owner, identity, old):
    try:
        signed = signer(owner, identity)
        if old and signed.loads(raw["choice"]) == "saved":
            p = old.config["place"]
        else:
            p = signed.loads(raw["choice"], max_age=900)
    except (BadData, KeyError):
        raise Fault("choice") from None
    providers = [raw.get("primary")]
    if raw.get("backup"):
        providers.append(raw["backup"])
    try:
        c = w.configuration(p, providers, int(raw.get("minutes", "")))
    except (ValueError, TypeError, KeyError, OverflowError):
        raise Fault("configuration") from None
    for i, member in enumerate(providers):
        if raw.get("consent" + str(i)) != member:
            raise Fault("consent" + str(i))
    return c


def command(op, old, owner, identity):
    from .connections import mutate

    raw = request.form
    if old and "providers" not in old.config:
        raise Fault("configuration")
    if old and old.review and op != "save":
        raise Fault("review")
    if op == "search":
        if raw.get("permission") != "yes":
            raise Fault("permission")
        try:
            q = w.query(raw.get("query"))
        except ValueError:
            raise Fault("query") from None
        return ipc.call(
            "test",
            owner=scope(owner, identity),
            config=dict(operation=w.SEARCH, query=q),
            **identity,
        )
    if not raw.get("name", "").strip():
        raise Fault("name")
    c = proposal(raw, owner, identity, old)
    token = raw.get("token", "").encode()
    if op == "test":
        member = raw.get("member")
        if member not in c["providers"]:
            raise Fault("configuration")
        if member != w.PIRATE:
            token = b""
        return ipc.call(
            op,
            token,
            config=c | dict(operation=member),
            owner=scope(owner, identity),
            **identity,
        )
    if op != "save":
        raise Fault("configuration")
    if old and raw.get("review") != "yes":
        raise Fault("review")
    draft = records.prepare(
        old, raw["name"], "enabled" in raw, c, token, clear=True, confirmed=True
    )
    return mutate(old, draft) | dict(
        binding=draft.instance + draft.revision if draft.enabled else ""
    )


def options(db):
    result = []
    for source in db.scalars(select(d.Source).where(d.Source.kind == "weather")):
        try:
            s = records.weather_source(db, source)
        except Fault:
            continue
        result.append(dict(key=s.instance + s.revision, name=s.name, id=source.id))
    return result


def utility(op, database):
    raw = request.form
    if op == "sample":
        key = raw["binding"]
        with database.transaction() as db:
            source, _, _ = records.current(db, key[:64], key[64:])
            records.weather_source(db, source)
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from postcardscene.settings import get_timezone

        data = ipc.call("status", instance=key[:64], revision=key[64:])
        if data.get("success"):
            data["last"] = datetime.fromtimestamp(
                data["success"], ZoneInfo(get_timezone(database))
            ).strftime("%d %b %H:%M %Z")
        return data
    if raw.get("confirm") != "yes":
        raise Fault("review")
    with database.transaction(write=True) as db:
        from flask_login import current_user

        from postcardscene.accounts import Administrator

        if not db.scalar(
            select(Administrator.id).where(Administrator.session_id == current_user.id)
        ):
            raise Fault("expired")
        records.set_saver(db, raw["revision"], raw["binding"], raw["units"])
    return dict(location=url_for("display.index", _anchor="saver"))
