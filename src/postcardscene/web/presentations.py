"""Authenticated draft management, read-only review and explicit selection."""

from datetime import UTC, datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask import (
    session as login_session,
)
from flask_login import current_user, login_required
from flask_wtf.csrf import generate_csrf
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from postcardscene import domain
from postcardscene import guided_photos as guided
from postcardscene.draft_snapshot import TOKEN, DraftLimitError
from postcardscene.draft_store import PhotoDraft
from postcardscene.filesystem_source import InvalidSource, PathPolicy
from postcardscene.persistence import DatabaseError
from postcardscene.photo_drafts import (
    PAGE_SIZE,
    Conflict,
    Drafts,
    Summary,
    copy_content,
)
from postcardscene.presentations import (
    ConfirmationError,
    MissingDependency,
    inspect_saved,
)
from postcardscene.settings import read_playback_settings
from postcardscene.web.composition_forms import database, database_error
from postcardscene.web.photo_editor import ERRORS, editor
from postcardscene.web.presentation_labels import (
    descriptions,
    original_context,
    references,
)
from postcardscene.web.presentation_receipts import feedback, receipt

presentations = Blueprint("presentations", __name__, url_prefix="/presentations")
presentations.register_error_handler(DatabaseError, database_error)
presentations.register_error_handler(SQLAlchemyError, database_error)


def drafts():
    try:
        policy = PathPolicy(current_app.config["MEDIA_ALLOWED_ROOTS"])
    except InvalidSource:
        policy = PathPolicy(())
    # A fresh sign-in gets a new CSRF seed even when the account session
    # identity is unchanged (for example after browser expiry).
    generate_csrf()
    return Drafts(
        database(),
        policy,
        current_user.get_id(),
        login_context=login_session["csrf_token"],
    )


@presentations.app_template_filter()
def modified(ns):
    return datetime.fromtimestamp(ns / 1e9, UTC).strftime("%d %b %Y %H:%M:%S UTC")


def cursor():
    if "at" not in request.args:
        return None
    moment = request.args.get("at", type=int)
    key = request.args.get("key", "")
    if not moment or not 0 < moment < 2**63 or not TOKEN.fullmatch(key):
        abort(400)
    return Summary(key, "", "", moment)


def page_params(anchor):
    if not anchor:
        return {}
    params = dict(at=anchor.modified_ns, key=anchor.id)
    if "previous" in request.args:
        params["previous"] = 1
    return params


@presentations.get("")
@login_required
def index():
    return manager(drafts())


def rename_feedback(page, rejected, error):
    # Never attach a rejected edit to a newer revision during the manager reread.
    for item in page:
        if item.id == rejected.id and item.revision == rejected.revision:
            return None, dict(id=item.id, name=request.form["name"], error=error)
    return "Draft changed or missing. Check Drafts and saved presentations.", None


def manager(book, error=None, *, rejected=None):
    anchor = cursor()
    backward = "previous" in request.args
    rows = []
    with book.database.transaction() as session:
        active = read_playback_settings(session).active_sequence_id
        sequences = {row.id: row for row in domain.list_sequences(session)}
        labels = descriptions(session, sequences.values(), active)

        rich_drafts = session.execute(
            select(PhotoDraft.id, PhotoDraft.name, PhotoDraft.modified_ns)
            .where(PhotoDraft.kind == "rich", PhotoDraft.owner == book.owner(session))
            .order_by(PhotoDraft.modified_ns.desc())
        ).all()
        copies = [
            (
                key,
                labels[key],
                domain.rich_sequence(session, key),
                sequences[key].instance,
            )
            for key in sequences
        ]
        baselines = {}
        for key in sequences:
            review = inspect_saved(session, key)
            if isinstance(review, MissingDependency):
                rows.append(dict(id=key, label=labels[key], missing=review.guidance))
                continue
            if review:
                baselines[key] = review.baseline
            if not copy_content(review, book.policy):
                continue
            labels[key] = labels[key].guided(review)
            rows.append(
                dict(
                    id=key,
                    label=labels[key],
                    copy_proof=guided.copy_proof(book, review),
                    edit=guided.edit_proof(book, review),
                    delete=guided.delete_proof(book, review.baseline)
                    if key != active
                    else None,
                )
            )
        page, targets = book.page_with_targets(session, anchor, previous=backward)
        contexts = {
            key: original_context(target, sequences, labels, baselines, active)
            for key, target in targets.items()
        }
    rename = None
    manage = url_for(".manage", **page_params(anchor))
    deleted = feedback(book, manage) if not error else None
    if deleted and not any(item.id == deleted for item in page):
        deleted = "create" if book.policy.allowed_roots else "drafts"
    if rejected:
        error, rename = rename_feedback(page, rejected, error)
    return render_template(
        "presentations.html",
        rich_drafts=rich_drafts,
        copies=copies,
        deleted=deleted,
        rows=rows,
        damaged=active is not None and active not in labels,
        selected=labels.get(active, "Unavailable" if active else None),
        contexts=contexts,
        draft_refs=references(item.id for item in page),
        active=active,
        roots=book.policy.allowed_roots,
        drafts=page,
        manage=manage,
        rename=rename,
        error=error,
        previous=bool(anchor and not backward or backward and len(page) == PAGE_SIZE),
        following=bool(backward or len(page) == PAGE_SIZE),
    )


def start_draft(book, action):
    if action == "create":
        return book.create()
    identity = request.form.get("source", type=int)
    if not identity or not 0 < identity < 2**63:
        abort(400)
    if action == "edit":
        return guided.start_edit(book, identity, request.form.get("edit_proof"))
    source, _ = guided.saved_review(book, identity)
    if request.form.get("original") != guided.copy_proof(book, source):
        raise Conflict("Original changed. Review it before copying.")
    return book.create(copy=source)


@presentations.post("")
@login_required
def manage():
    book = drafts()
    action = request.form.get("action")
    try:
        if action in ("create", "copy", "edit"):
            draft = start_draft(book, action)
            if draft.low_space:
                flash("Database space is low. Free space soon.")
            return redirect(url_for(".edit", identity=draft.summary.id))
        summary = Summary(request.form["id"], request.form["revision"], "", 0)
        if action == "rename":
            if book.rename(summary, request.form["name"]).low_space:
                flash("Database space is low. Free space soon.")
        elif action == "delete":
            anchor = cursor()
            book.delete(summary)
            following = request.form.get("next", "")
            focus = following if TOKEN.fullmatch(following) else "create"
            params = page_params(anchor)
            token = receipt(book, url_for(".index", **params), focus)
            destination = url_for(".index", receipt=token, _anchor="deleted", **params)
            if request.accept_mimetypes.best == "application/json":
                return dict(url=destination)
            return redirect(destination)
        else:
            abort(400)
    except ValueError as exc:
        if action == "delete" and request.accept_mimetypes.best == "application/json":
            return dict(error=str(exc)), 409
        if action == "rename" and isinstance(exc, DraftLimitError):
            return manager(book, str(exc), rejected=summary), 409
        return manager(book, str(exc)), 409
    return redirect(url_for(".index", _anchor="draft-" + summary.id))


@presentations.route("/draft/<identity>", methods=["GET", "POST"])
@login_required
def edit(identity):
    book = drafts()
    if request.method == "POST":
        return editor(book, identity)
    try:
        draft = book.resume(identity)
    except ValueError as exc:
        return manager(book, str(exc)), 409
    with book.database.transaction() as session:
        active = read_playback_settings(session).active_sequence_id
        sequences = {row.id: row for row in domain.list_sequences(session)}
        labels = descriptions(session, sequences.values(), active)
        selected = labels.get(active, "Unavailable" if active else None)
        original = None
        if draft.content.baseline:
            key, instance, _ = draft.content.baseline
            if key in sequences and sequences[key].instance == instance:
                original = labels[key]
    return render_template(
        "presentation_edit.html",
        original=original,
        draft=draft,
        selected=selected,
        roots=book.policy.allowed_roots,
    )


@presentations.route("/<int:identity>", methods=["GET", "POST"])
@login_required
def review(identity):
    if identity > 2**63 - 1:
        abort(404)
    book = drafts()
    reason = None
    if request.method == "POST":
        try:
            guided.show(book, identity, request.form.get("confirm"))
        except (Conflict, ConfirmationError) as error:
            reason = ERRORS.get(
                str(error),
                "The presentation or selection changed. Review it again before confirming.",
            )
            if isinstance(error, ConfirmationError) and error.index is not None:
                reason = f"Group {error.index + 1} · {reason}"
        else:
            flash("Selected for the frame · playback unverified.")
            return redirect(url_for(".review", identity=identity))
    try:
        with book.database.transaction() as session:
            saved, marker = guided.review_in_session(book, session, identity)
            if not copy_content(saved, book.policy):
                abort(409)
            labels = descriptions(session, domain.list_sequences(session), saved.active)
    except Conflict as exc:
        return manager(book, str(exc)), 409
    return render_template(
        "presentation_review.html",
        review=saved,
        outcome=feedback(
            book, url_for(".review", identity=identity), instance=saved.baseline[1]
        ),
        incoming=labels[identity].guided(saved),
        selected=labels.get(saved.active),
        reason=reason or saved.reason,
        marker=marker,
    )


@presentations.post("/<int:identity>/delete")
@login_required
def delete(identity):
    return delete_response(identity, "presentations.index")


def delete_response(identity, destination):
    proofs = request.form.getlist("delete_proof")
    try:
        guided.delete_saved(drafts(), identity, proofs[0] if len(proofs) == 1 else None)
    except Conflict as exc:
        return render_template(
            "saved_delete_error.html",
            selected=isinstance(exc, guided.Selected),
            reason=str(exc),
            destination=destination,
        ), 409
    flash("Saved presentation deleted.", "success")
    return redirect(url_for(destination))
