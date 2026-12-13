"""Authenticated, tab-local photo preparation and explicit selection."""

from contextlib import closing
from dataclasses import asdict
from functools import partial
from hashlib import sha256
from itertools import batched
from pathlib import Path
from time import monotonic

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
from flask_login import login_required
from flask_wtf import FlaskForm
from sqlalchemy.exc import SQLAlchemyError
from wtforms import IntegerField, SelectField, StringField
from wtforms.validators import InputRequired, Length, NumberRange

from postcardscene import domain
from postcardscene.filesystem_source import InvalidSource, PathPolicy
from postcardscene.persistence import DatabaseError
from postcardscene.photo_client import PhotoClient, photos
from postcardscene.photo_picks import CHECK_BATCH, MAX_EDITOR_PICKS, validate_picks
from postcardscene.presentations import (
    UNSUPPORTED_BATCH,
    Choices,
    ConfirmationError,
    activate_review,
    presentation,
    review_saved,
    save_groups,
    save_inactive,
)
from postcardscene.settings import read_playback_settings
from postcardscene.web.composition_forms import database, database_error

presentations = Blueprint("presentations", __name__, url_prefix="/presentations")
presentations.register_error_handler(DatabaseError, database_error)
presentations.register_error_handler(SQLAlchemyError, database_error)

ERRORS = {
    "no_picks": "No eligible picks. Check for missing, renamed or unsupported photos. Restore the original names or change your choices.",
    "runtime": "Photo setup is unavailable. Check that the runtime is running with the same approved roots.",
    "invalid": "Check the approved folder path. Use a direct local path without links. For changed photos, refresh under Advanced → Sources.",
    "unavailable": "Folder unavailable. Check the path and runtime read permissions.",
    "empty": "No files found. Include subfolders or choose another folder.",
    "unsupported": "No supported photos found in the sample. Try a folder with JPEG or PNG photos.",
    "limit": "Sample limit reached. Try a smaller folder or smaller images.",
    "timeout": "Photo setup took too long. Check storage and try again.",
}
CHANGED = "The presentation or selection changed. Review it again before confirming."


class Editor(FlaskForm):
    path = StringField(
        "Local folder path", validators=[InputRequired(), Length(max=4096)]
    )
    recursive = SelectField(
        "Include subfolders?",
        choices=[
            ("", "Choose…"),
            ("no", "No, this folder only"),
            ("yes", "Yes, include subfolders"),
        ],
        validators=[InputRequired()],
    )
    name = StringField(
        "Presentation name",
        validators=[InputRequired(), Length(min=1, max=128)],
        filters=[lambda value: value.strip() if value else value],
    )
    fit = SelectField(
        "Photo size",
        choices=[
            ("contain", "Fit · show the whole photo"),
            ("cover", "Fill · crop to the frame"),
        ],
        validators=[InputRequired()],
    )
    dwell = IntegerField(
        "Seconds per photo", validators=[InputRequired(), NumberRange(min=1, max=86400)]
    )
    mode = SelectField(
        "Order",
        choices=[("ordered", "In order"), ("shuffle", "Shuffle")],
        validators=[InputRequired()],
    )

    picks = None

    def choices(self):
        return Choices(
            self.name.data,
            self.path.data,
            self.recursive.data == "yes",
            self.fit.data,
            self.dwell.data,
            self.mode.data,
            self.picks,
        )


def roots():
    try:
        return PathPolicy(current_app.config["MEDIA_ALLOWED_ROOTS"]).allowed_roots
    except InvalidSource:
        return ()


def read_photos(
    action,
    path,
    recursive=False,
    candidates=None,
    *,
    kind="local_directory",
    deadline=None,
    client=None,
):
    if not path or not any(Path(path).is_relative_to(root) for root in roots()):
        return {"error": "invalid"}
    return photos(
        action, path, recursive, candidates, kind=kind, deadline=deadline, client=client
    )


def saved_presentation(session, identity):
    if identity > 2**63 - 1 or not (row := session.get(domain.Sequence, identity)):
        abort(404)
    saved = presentation(session, row)
    if saved is None:
        abort(409)
    return saved


@presentations.get("")
@login_required
def index():
    with database().transaction() as session:
        active = read_playback_settings(session).active_sequence_id
        sequences = domain.list_sequences(session)
        rows = [saved for row in sequences if (saved := presentation(session, row))]
        selected = next((row.name for row in sequences if row.id == active), None)
    return render_template(
        "presentations.html", rows=rows, selected=selected, active=active, roots=roots()
    )


def fingerprint(value):
    return sha256(repr(value).encode()).hexdigest()


@presentations.route("/new", methods=["GET", "POST"])
@presentations.get("/<int:identity>/copy")
@login_required
def edit(identity=None):
    defaults = {}
    with database().transaction() as session:
        defaults["dwell"] = read_playback_settings(session).default_scene_dwell_seconds
        if identity is not None:
            choices = saved_presentation(session, identity).choices
            defaults = asdict(choices)
            defaults.update(
                name="Copy of " + choices.name[:120],
                recursive="yes" if choices.recursive else "no",
            )
    form = Editor(data=defaults)
    if request.method == "GET":
        form.picks = defaults.get("picks")
        return editor_page(form)
    return edit_folder(form)


def edit_folder(form):
    form.path.data = request.form.get("browse") or form.path.data
    if form.path.data:
        form.path.data = str(Path(form.path.data))
    action = request.form.get("action")
    if action == "whole":
        return editor_page(form)
    if action == "choose" or "explicit" in request.form or "pick" in request.form:
        return edit_picks(form, action)
    if "browse" in request.form:
        reply = read_photos("browse", form.path.data)
        if "folders" in reply:
            parent = Path(form.path.data).parent
            if any(parent.is_relative_to(r) for r in roots()):
                reply["parent"] = parent
        return editor_page(form, **reply)
    return preview(form)


def edit_picks(form, action):
    form.recursive.data = "no"
    form.picks = request.form.getlist("pick")
    if not form.path.data or len(form.path.data) > 4096:
        return editor_page(form, error="invalid")
    try:
        form.picks = validate_picks(form.picks, limit=MAX_EDITOR_PICKS)
    except ValueError:
        return editor_page(
            form,
            notice=f"Choose up to {MAX_EDITOR_PICKS} distinct photos from this folder. Uncheck unwanted names and try again.",
        )
    if action == "add":
        name = request.form.get("exact", "")
        reply = read_photos("lookup", form.path.data, candidates=name)
        if "error" in reply:
            return editor_page(form, exact=name, **reply)
        if not reply["names"]:
            return editor_page(
                form, exact=name, notice="Photo not found. Check the exact file name."
            )
        if name not in form.picks:
            form.picks = (*form.picks, name)
        if len(form.picks) > MAX_EDITOR_PICKS:
            return editor_page(
                form,
                notice=f"Choose up to {MAX_EDITOR_PICKS} photos. Uncheck unwanted names.",
            )
        return editor_page(form)
    if action == "choose":
        return editor_page(form, **read_photos("list_photos", form.path.data))
    if not form.picks:
        return editor_page(
            form, notice="Choose at least one photo or switch to the whole folder."
        )
    if action == "review":
        return editor_page(form)
    return preview(form)


def preview(form):
    if not form.validate_on_submit():
        return editor_page(form, notice="Check the highlighted fields.")
    choices = form.choices()
    if choices.picks is None:
        reply = read_photos("sample", choices.path, choices.recursive)
    else:
        reply = read_photos("picks", choices.path, False, choices.picks)
    if "error" in reply:
        return editor_page(form, **reply)
    marker = fingerprint(choices)
    if request.form.get("action") == "save":
        if request.form.get("preview") == marker:
            identity = save_inactive(database(), choices, reply["images"][0]["item"])
            flash("Saved inactive. The selection has not changed.")
            return redirect(url_for(".review", identity=identity))
        reply["notice"] = "Settings changed. Review the updated preview before saving."
    return editor_page(form, preview=marker, choices=choices, **reply)


def editor_page(form, **context):
    return render_template(
        "presentation_edit.html",
        form=form,
        max_picks=MAX_EDITOR_PICKS,
        roots=roots(),
        errors=ERRORS,
        **context,
    )


def sample_groups(selection):
    """Preview one representative per reviewed group under one deadline."""
    deadline = monotonic() + 5
    with closing(PhotoClient()) as client:
        samples = []
        for group in selection.groups:
            folder = group.folder
            batches = (
                (None,) if group.picks is None else batched(group.picks, CHECK_BATCH)
            )
            unsupported = False
            for batch in batches:
                reply = read_photos(
                    "sample" if batch is None else "picks",
                    folder.path,
                    folder.recursive,
                    batch,
                    kind=folder.kind,
                    client=client,
                    deadline=deadline,
                )
                if reply.get("images"):
                    samples.append(reply["images"][0])
                    break
                if reply["error"] != "no_picks":
                    raise ConfirmationError(reply["error"])
                unsupported |= bool(reply.get("unsupported"))
            else:
                raise ConfirmationError("unsupported" if unsupported else "no_picks")
    return samples


def save_reviewed(db, selection, **settings):
    """Repeat live checks before the writer revalidates the Source bindings."""
    sample_groups(selection)
    return save_groups(db, selection, PathPolicy(roots()), **settings)


def activate_photos(db, reviewed, *, deadline=None):
    """Use one disposable runtime helper for the entire confirmation."""
    with closing(PhotoClient()) as client:
        activate_review(db, reviewed, partial(check_batch, client), deadline=deadline)


def check_batch(client, saved, batch, deadline):
    choices = saved.choices
    action = "check" if choices.picks is None else "check_picks"
    result = read_photos(
        action,
        choices.path,
        choices.recursive,
        batch,
        kind=saved.kind,
        deadline=deadline,
        client=client,
    )
    if result.get("images"):
        return tuple(result["images"][0]["item"])
    if result.get("error") == "unsupported":
        return UNSUPPORTED_BATCH
    if result.get("error") == "no_picks":
        return None
    raise ConfirmationError(result["error"])


@presentations.route("/<int:identity>", methods=["GET", "POST"])
@login_required
def review(identity):
    deadline = monotonic() + 5
    with database().transaction() as session:
        saved = saved_presentation(session, identity)
        reviewed = review_saved(session, identity)
    reason = reviewed.reason
    marker = fingerprint(reviewed)
    if request.method == "POST" and not reason:
        if request.form.get("confirm") != marker:
            reason = CHANGED
        else:
            try:
                activate_photos(database(), reviewed, deadline=deadline)
            except ConfirmationError as error:
                reason = ERRORS.get(str(error), CHANGED)
            else:
                flash("Selection saved. Playback has not been verified.")
                return redirect(url_for(".review", identity=identity))
    return render_template(
        "presentation_review.html",
        saved=saved,
        active=reviewed.active,
        reason=reason,
        unavailable=reviewed.groups[0].unavailable,
        marker=marker,
    )
