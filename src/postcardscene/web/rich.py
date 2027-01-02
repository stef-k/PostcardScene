"""Authenticated editor. Media requests never hold a database transaction."""

from time import monotonic

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import login_required
from sqlalchemy.exc import SQLAlchemyError

from postcardscene import domain as d
from postcardscene import rich_drafts as drafts
from postcardscene import rich_review
from postcardscene import rich_scenes as rich
from postcardscene.persistence import DatabaseError
from postcardscene.photo_client import photos
from postcardscene.photo_groups import approved_folder
from postcardscene.web.presentation_labels import descriptions
from postcardscene.web.presentations import drafts as book_for_request
from postcardscene.web.presentations import modified
from postcardscene.web.video_preview import _request, authorize

editor = Blueprint("rich", __name__, url_prefix="/presentations/rich")


@editor.errorhandler(ValueError)
@editor.errorhandler(DatabaseError)
@editor.errorhandler(SQLAlchemyError)
def failure(error):
    storage = isinstance(error, (DatabaseError, SQLAlchemyError))
    message = (
        "Check database health and reload before retrying." if storage else str(error)
    )
    if request.is_json:
        return {"error": message}, 503 if storage else 409
    flash(message)
    return redirect(url_for("presentations.index"))


@editor.post("")
@login_required
def create():
    guided = request.form.get("guided") == "immich" and not request.form.get("kind")
    key = drafts.create(
        book_for_request(),
        request.form.get("kind"),
        request.form.get("key", type=int),
        instance=request.form.get("instance"),
        guided=guided,
    )
    return redirect(url_for(".edit", key=key, guided="immich" if guided else None))


def options(session):
    widgets = []
    for widget in d.list_widgets(session):
        if not widget.enabled:
            continue
        try:
            spec = rich.copy_widget(session, widget)
            rich.validate_content(spec, True)
            widgets.append(spec)
        except ValueError:
            continue
    from .connections import secure
    from .data_sources import options as data_options
    from .weather import options as weather_options

    return dict(
        weather=secure(),
        presets=rich.PRESETS,
        blank=drafts.blank(),
        widgets=widgets,
        sources=[
            dict(
                name=s.name,
                key=rich.binding(s),
                web=s.kind == "web_url",
                immich=s.kind == "immich",
            )
            for s in d.list_sources(session)
            if s.enabled
            and (s.kind in d.SOURCE_KINDS or (secure() and s.kind == "immich"))
        ]
        + (
            [
                dict(name=s["name"], key=s["key"], web=False, weather=True)
                for s in weather_options(session)
            ]
            + data_options(session)
            if secure()
            else []
        ),
    )


@editor.get("/<key>")
@login_required
def edit(key):
    book = book_for_request()
    with book.database.transaction() as session:
        row, data = drafts.read(book, session, key)
        if request.args.get("status"):
            return dict(revision=row.revision)
        if request.args.get("revision") not in (None, row.revision):
            raise ValueError(
                "Draft changed during Source setup. Resume to check the destination."
            )
        original = data["original"]
        if original:
            kind, identity = original
            record = session.get(
                d.Sequence if kind == "sequence" else d.Scene, identity
            )
            original = [kind, record.name if record else "Missing"]
        return render_template(
            "rich.html",
            key=key,
            state=dict(
                **options(session),
                show=data["show"],
                pending=data["pending"],
                revision=row.revision,
                original=original,
            ),
        )


@editor.post("/<key>")
@login_required
def change(key):
    book = book_for_request()
    body = request.get_json()
    if type(body) is not dict or type(body.get("revision")) is not str:
        raise ValueError("Missing draft revision.")
    action = body.get("action")
    if action in ("sample", "picker", "video"):
        if action == "picker":
            body.setdefault("folder", None)
        rich.fields(
            body,
            "action revision index"
            + {"sample": "", "picker": " source folder", "video": " position"}[action],
        )
        return sample(book, key, body)
    if action in ("review", "delete", "save"):
        rich.fields(
            body, "action revision proof" if action == "save" else "action revision"
        )
    if action == "review":
        with book.database.transaction() as session:
            row, data = drafts.read(book, session, key, body["revision"])
            proof, refresh, _ = drafts.review(book, session, row, data)
            summaries = []
            for item in data["show"]["scenes"]:
                scene = item["scene"]
                plan = rich_review.plan(book, session, scene)
                summaries.append([entry[0] if entry else "" for entry in plan])
            return dict(proof=proof, pending=len(refresh), summaries=summaries)
    with book.writer(cleanup=action == "delete") as (session, owner, warning):
        row, data = drafts.read(book, session, key, body["revision"])
        if action == "delete":
            session.delete(row)
            return dict(url=url_for("presentations.index"))
        if action == "save":
            identity = drafts.save(book, session, row, data, body.get("proof"))
            return dict(url=url_for(".show", identity=identity))
        rich.fields(body, "action revision show decisions")
        if action != "update":
            raise ValueError("Unknown draft operation.")
        drafts.update(row, data, body["show"], body["decisions"])
        chosen = [
            layer
            for item in data["show"]["scenes"]
            for layer in item["scene"]["layers"]
            if layer["widget"] and layer["widget"]["source"]
        ]
        rich.resolve_sources(session, [dict(layers=chosen)])
        return dict(
            revision=row.revision, modified=modified(row.modified_ns), warning=warning
        )


def selection(book, session, key, revision, index):
    _, data = drafts.read(book, session, key, revision)
    scenes = data["show"]["scenes"]
    if not rich.number(index, 0, len(scenes) - 1):
        raise ValueError("Choose a Scene.")
    scene = scenes[index]["scene"]
    return scene, rich_review.plan(book, session, scene)


def video_choice(book, session, key, context):
    revision, index, pos = context
    scene, plan = selection(book, session, key, revision, index)
    if (
        not rich.number(pos, 0, len(plan) - 1)
        or not plan[pos]
        or not plan[pos][2]
        or scene["layers"][pos]["widget"]["kind"] != "video"
    ):
        raise ValueError("No current video. Refresh the catalog.")
    _, folder, cells = plan[pos]
    name = cells[0][0]
    if "/" in name:
        from pathlib import Path

        return folder.kind, str(Path(folder.path) / Path(name).parent), Path(name).name
    return folder.kind, folder.path, name


def sample(book, key, body):
    deadline = monotonic() + 5
    context = (body["revision"], body.get("index"), body.get("position"))
    with book.database.transaction() as session:
        scene, plan = selection(book, session, key, *context[:2])
        if body["action"] == "video":
            choice = video_choice(book, session, key, context)
        if body["action"] == "picker":
            source = next(
                (
                    s
                    for s in d.list_sources(session)
                    if rich.binding(s) == body.get("source")
                ),
                None,
            )
            if (
                not source
                or not source.enabled
                or not any(
                    layer["widget"]
                    and layer["widget"]["source"] == rich.binding(source)
                    and layer["widget"]["kind"] in rich.STILLS
                    for layer in scene["layers"]
                )
            ):
                raise ValueError("Choose a folder.")
            folder = approved_folder(session, source.id, book.policy)
    if body["action"] == "video":
        return authorize() or _request(choice, key, rich_context=context)
    if body["action"] == "picker":
        reply = photos(
            "list_photos",
            folder.path,
            folder.recursive,
            body["folder"],
            kind=folder.kind,
            deadline=deadline,
        )
        if "error" in reply:
            raise ValueError("Cannot list this folder. Check the Source and retry.")
    else:
        reply = dict(layers=rich_review.probe(scene, plan, deadline))
    with book.database.transaction() as session:
        if selection(book, session, key, *context[:2]) != (scene, plan):
            raise ValueError("Selection changed. Retry.")
    return reply


@editor.route("/show/<int:identity>", methods=["GET", "POST"])
@login_required
def show(identity):
    book = book_for_request()
    if identity > 2**63 - 1:
        raise ValueError("Invalid presentation.")
    if request.method == "POST":
        if "action" in request.form:
            from .immich import show_command

            try:
                return show_command(book, identity)
            except ValueError as error:
                from .connection_feedback import MESSAGES

                return dict(
                    error=MESSAGES.get(
                        str(error),
                        "Check every placement and review again. Playback was not changed.",
                    )
                ), 409
        rich_review.activate(book, identity, request.form.get("proof"))
        flash("Selection saved. Check observed playback on Overview.")
        return redirect(url_for("presentations.index"))
    with book.database.transaction() as session:
        proof, plans = rich_review.activation(book, session, identity)
        from postcardscene.settings import read_playback_settings

        current = read_playback_settings(session).active_sequence_id
        labels = descriptions(session, d.list_sequences(session), current)
        return render_template(
            "rich_show.html",
            remote=any(
                "immich" in layer["widget"]["configuration"]
                for scene, _ in plans
                for layer in scene["layers"]
            ),
            proposed=labels[identity],
            selected=labels.get(current, "Unavailable") if current else "None / Idle",
            proof=proof,
            plans=plans,
            show=d.get_sequence(session, identity),
        )
