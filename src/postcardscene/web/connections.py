"""Authenticated Sources journey. Only the runtime can contact GitLab."""

import hashlib
import ipaddress
import re
from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    abort,
    current_app,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required
from flask_wtf import FlaskForm
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from wtforms import BooleanField, PasswordField, SelectField, StringField

from postcardscene import domain as d
from postcardscene.accounts import Administrator
from postcardscene.connections import files, ipc, records
from postcardscene.connections.destination import origin
from postcardscene.connections.records import Fault
from postcardscene.persistence import DatabaseError
from postcardscene.settings import get_timezone, read_playback_settings

from . import data_sources, immich, weather
from .connection_feedback import MESSAGES, summary
from .sources import database, return_to_editor

connections = Blueprint("connections", __name__, url_prefix="/sources/connections")


class Form(FlaskForm):
    name = StringField("Name", render_kw={"maxlength": 128})
    network = SelectField(
        "Network",
        choices=[("public", "Public"), ("private", "Approved private network")],
    )
    origin = StringField(
        "HTTPS origin",
        render_kw={"placeholder": "https://gitlab.example.org", "autocomplete": "off"},
    )
    project = StringField("Project number", render_kw={"inputmode": "numeric"})
    auth = SelectField(
        "Access method", choices=[("anonymous", "Anonymous"), ("token", "Token")]
    )
    token = PasswordField(
        "Token",
        render_kw={"autocomplete": "off", "spellcheck": "false", "maxlength": 512},
    )
    minutes = StringField(
        "Refresh every (minutes)", default="15", render_kw={"inputmode": "numeric"}
    )
    originals = BooleanField("Allow original photos")
    enabled = BooleanField("Enabled", default=True)


def secure():
    config = current_app.config
    mode = config.get("WEB_TRANSPORT_MODE", "direct_http")
    if mode == "reverse_proxy_https":
        return request.is_secure and config.get("SESSION_COOKIE_SECURE")
    if mode != "direct_http" or request.is_secure:
        return False
    host = ipaddress.ip_address(config.get("WEB_BIND_HOST", "127.0.0.1"))
    literal = f"[{host}]" if host.version == 6 else str(host)
    return (
        host.is_loopback
        and request.host == f"{literal}:{config.get('WEB_BIND_PORT', 8080)}"
    )


@connections.before_request
def protect():
    if not secure():
        abort(403)
    if request.method == "POST":
        if (
            request.headers.get("Origin") != request.host_url.rstrip("/")
            or request.mimetype != "application/x-www-form-urlencoded"
        ):
            abort(403)
        if any(len(values) != 1 for _, values in request.form.lists()):
            abort(400)


def uses(db, source):
    selected = read_playback_settings(db).active_sequence_id
    query = (
        select(d.Widget.name, d.Sequence.name, d.Sequence.id, d.Widget.configuration)
        .select_from(d.Widget)
        .outerjoin(d.ScenePlacement)
        .outerjoin(
            d.SequenceMembership,
            d.ScenePlacement.scene_id == d.SequenceMembership.scene_id,
        )
        .outerjoin(d.Sequence)
        .where(records.references(source.id))
        .distinct()
    )
    labels = (
        {
            field["id"]: field["label"]
            for field in source.configuration.get("fields", [])
        }
        if source.kind == "mapped_json"
        else {}
    )
    result = []
    for widget, show, identity, config in db.execute(query):
        if label := labels.get(config.get("mapping")):
            widget = f"{widget} · {label}"
        result.append((widget, show, bool(identity and identity == selected)))
    return result


@connections.get("/<instance>")
@login_required
def edit(instance):
    saved = None
    links = []
    blocked = False
    grants = files.available()
    if instance == "weather":
        with database().transaction() as db:
            return weather.page(db, None, [], Form(), authority())
    is_immich = instance == "immich"
    provider = instance if instance in ("feed", "mapped_json") else None
    if instance not in ("new", "immich", "feed", "mapped_json"):
        with database().transaction() as db:
            source = db.scalar(
                select(d.Source).where(
                    d.Source.instance == instance,
                    d.Source.kind.in_(d.CONNECTION_KINDS),
                )
            )
            if not source:
                abort(404)
            saved = records.snapshot(source, db.get(records.Binding, source.id))
            links = uses(db, source)
            if source.kind in ("feed", "mapped_json"):
                provider = source.kind
                for c in db.scalars(
                    select(records.Component).where(
                        records.Component.source_id == source.id
                    )
                ):
                    label = next(
                        (
                            f["label"]
                            for f in saved.config.get("fields", [])
                            if f["id"] == c.mapping_id
                        ),
                        source.name,
                    )
                    links.append(
                        (
                            f"Screensaver row {c.position + 1} · {label} · detach in Display",
                            None,
                            True,
                        )
                    )
            is_immich = source.kind == "immich"
            if source.kind == "weather":
                return weather.page(
                    db,
                    saved,
                    links,
                    Form(data=dict(name=saved.name, enabled=saved.enabled)),
                    authority(),
                )
        try:
            saved.authorize(grants)
        except Fault:
            blocked = True
    data = dict(saved.config, name=saved.name, enabled=saved.enabled) if saved else {}
    form = Form(data=data)
    if provider:
        form.origin.label.text = "Feed URL" if provider == "feed" else "JSON endpoint"
        form.origin.render_kw = {
            "maxlength": 2048,
            "autocomplete": "off",
            "placeholder": "https://example.org/news",
        }
        form.origin.data = (
            saved.config["origin"] + saved.config["path"] if saved else ""
        )
        form.token.label.text = "API key"
        form.auth.choices = [("anonymous", "Anonymous"), ("token", "X-Api-Key")]
    if is_immich:
        form.token.label.text = "API key"
        form.origin.render_kw = {
            "placeholder": "https://photos.example.org",
            "autocomplete": "off",
        }
    prefix = provider + " " if provider else "immich " if is_immich else ""
    grants = {
        k.removeprefix(prefix): v
        for k, v in grants.items()
        if k.startswith(prefix or "https://")
    }
    return render_template(
        "connection.html",
        immich=is_immich,
        provider=provider,
        back_to_draft=return_to_editor()
        if (is_immich or provider) and request.args.get("draft")
        else "",
        form=form,
        saved=saved,
        links=links,
        blocked=blocked,
        grants=grants,
    )


def fields():
    raw = request.form
    if not 1 <= len(raw.get("name", "").strip()) <= 128:
        raise Fault("name")
    try:
        target = origin(raw.get("origin", ""))
    except ValueError:
        raise Fault("origin") from None
    for name in ("project", "minutes"):
        if not re.fullmatch("[0-9]{1,19}", raw.get(name, "")):
            raise Fault(name)
    config = dict(
        version=1,
        origin=target.url,
        project=int(raw["project"]),
        network=raw.get("network"),
        auth=raw.get("auth"),
        minutes=int(raw["minutes"]),
    )
    token = raw.get("token", "").encode()
    if token:
        records.validate_token(token)
    return config, token


def mutate(old, draft):
    with database().transaction(write=True) as db:
        if (
            db.scalar(
                select(Administrator.id).where(
                    Administrator.session_id == current_user.id
                )
            )
            is None
        ):
            abort(403)
        if draft:
            if old and old.config.get("kind") in ("feed", "mapped_json"):
                source = records.current(db, old.instance, old.revision)[0]
                if (
                    uses(db, source)
                    and request.form.get("shared") != "yes"
                    and (old.config, old.enabled, old.envelope)
                    != (draft.config, draft.enabled, draft.envelope)
                ):
                    raise Fault("shared")
            records.save(db, old, draft)
        elif old:
            source, _, _ = records.current(db, old.instance, old.revision)
            d.remove_source(db, source.id)
        else:
            abort(400)
    return dict(
        location=url_for(
            "sources.index",
            _anchor="connection-" + draft.instance if draft else "connections",
        )
    )


def authority():
    return hashlib.sha256(
        (
            current_user.id
            + session["csrf_token"]
            + request.cookies.get("postcardscene_visit", "")
        ).encode()
    ).hexdigest()


def execute(op):
    raw = request.form
    if op in ("sample", "saver"):
        return weather.utility(op, database())
    identity = dict(instance=raw.get("instance", ""), revision=raw.get("revision", ""))
    form_owner = authority() + raw.get("nonce", "")
    owner = form_owner
    if raw.get("nonce"):
        owner = weather.scope(form_owner, identity)
    if op in ("poll", "cancel"):
        visit = request.environ.get("postcardscene.visit")
        if visit:
            visit.check()
        reply = ipc.call(op, owner=owner, handle=raw["handle"])
        if "part" in reply:
            return immich.assemble(reply, owner)
        if "saved" in reply or "albums" in reply:
            return immich.feedback(reply)
        if "choices" in reply:
            sign = weather.signer(form_owner, identity)
            for place in reply["choices"]:
                place["choice"] = sign.dumps(place)
                # JavaScript numbers cannot represent every signed 64-bit place ID.
                place["id"] = str(place["id"])
        return reply
    if op == "preview":
        return ipc.call(
            op,
            owner=owner,
            login=current_user.id,
            **identity,
            **{
                k: raw.get(k, "")
                for k in ("draft", "version", "scene", "position", "cell")
            },
        )
    if op == "browse":
        return ipc.call(
            op,
            owner=owner,
            **identity,
            **{k: raw.get(k, "") for k in ("view", "album", "direction", "session")},
        )
    if op == "status":
        data = ipc.call(op, **identity)
        return dict(message=summary(data, ZoneInfo(get_timezone(database()))))
    old = None
    if identity["instance"]:
        with database().transaction() as db:
            old = records.current(db, **identity)[2]
    if op == "retry":
        if not old:
            raise Fault("conflict")
        old.authorize(files.available())
        return ipc.call(op, **identity)
    if op == "remove" and old and raw.get("confirm") == old.name:
        return mutate(old, None)
    if (
        raw.get("provider") in ("feed", "mapped_json")
        or old
        and old.config.get("kind") in ("feed", "mapped_json")
    ):
        return data_sources.submit(op, old, owner, identity, mutate)
    if raw.get("provider") == "immich" or (
        old and records.provider(old.config) == "immich"
    ):
        return immich.submit(op, old, owner, identity, mutate)
    if raw.get("nonce"):
        return weather.command(op, old, form_owner, identity)
    if old and "providers" in old.config:
        raise Fault("configuration")
    if op not in ("save", "test"):
        abort(400)
    config, token = fields()
    if (
        old
        and old.config["auth"] == "token"
        and config["auth"] == "anonymous"
        and raw.get("clear") != "yes"
    ):
        raise Fault("clear")
    if op == "test":
        records.validate(config, files.available())
        if old:
            old.authorize(files.available())
        return ipc.call(op, token, config=config, owner=owner, **identity)
    draft = records.prepare(
        old,
        raw["name"],
        "enabled" in raw,
        config,
        token,
        clear=raw.get("clear") == "yes",
        confirmed=raw.get("review") == "yes",
    )
    if config["network"] == "private" and raw.get("addresses") != " ".join(
        draft.approved
    ):
        raise Fault("approval")
    return mutate(old, draft)


@connections.post("")
@login_required
def command():
    try:
        result = execute(request.form.get("op"))
        if "reason" in result:
            result["message"] = MESSAGES.get(result["reason"], MESSAGES["invalid"])
            if result["reason"] == "query" and request.form.get("op") == "poll":
                result["message"] = "Check album access or change the selection."
            if result.get("wait"):
                result["message"] += f" Wait {result['wait']} seconds."
        return result
    except Fault as error:
        return dict(error=str(error), message=MESSAGES[str(error)]), 409
    except d.DomainError:
        return dict(error="used", message=MESSAGES["used"]), 409
    except (DatabaseError, SQLAlchemyError):
        return dict(error="storage", message=MESSAGES["storage"]), 503
