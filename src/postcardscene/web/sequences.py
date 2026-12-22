"""Authenticated complete Sequence configuration; draft ordering never writes."""

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import login_required
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.datastructures import MultiDict
from wtforms import FieldList, Form, FormField, HiddenField, IntegerField, SelectField
from wtforms.validators import InputRequired, NumberRange, Optional

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene.persistence import DatabaseError
from postcardscene.saved_configuration import selection_identity
from postcardscene.settings import read_playback_settings
from postcardscene.web.composition_forms import NamedForm, database, database_error
from postcardscene.web.presentation_labels import descriptions
from postcardscene.web.presentations import delete_response, drafts

sequences = Blueprint("sequences", __name__, url_prefix="/sequences")
sequences.register_error_handler(DatabaseError, database_error)
sequences.register_error_handler(SQLAlchemyError, database_error)


class SelectionUnavailable(d.DomainError):
    """Creation could accidentally activate the new Sequence."""


class OccurrenceForm(Form):
    scene_id = SelectField("Scene", coerce=int, validators=[InputRequired()])
    duration_override_seconds = IntegerField(
        "Duration override in seconds (optional)",
        validators=[Optional(), NumberRange(min=1, max=86400)],
    )


class SequenceForm(NamedForm):
    edit_proof = HiddenField(default="")
    mode = SelectField("Mode", choices=[("ordered", "Ordered"), ("shuffle", "Shuffle")])
    occurrences = FieldList(FormField(OccurrenceForm))


def existing_sequence(session, sequence_id):
    sequence = session.get(d.Sequence, sequence_id)
    if sequence is None:
        abort(404)
    return sequence


def sequence_data(session, sequence):
    return dict(
        id=sequence.id,
        name=sequence.name,
        mode=sequence.mode,
        enabled=sequence.enabled,
        occurrences=[
            dict(
                scene_id=row.scene_id,
                duration_override_seconds=row.duration_override_seconds,
                name=scene.name,
                layout=scene.layout,
                enabled=scene.enabled,
            )
            for row in d.list_sequence_memberships(session, sequence.id)
            for scene in [d.get_scene(session, row.scene_id)]
        ],
    )


@sequences.get("")
@login_required
def index():
    with database().transaction() as session:
        sequences = d.list_sequences(session)
        rows = [sequence_data(session, row) for row in sequences]
        active = read_playback_settings(session).active_sequence_id
        labels = descriptions(session, sequences, active)
    return render_template(
        "sequences.html", labels=labels, sequences=rows, active=active
    )


def change_draft(form, action):
    """Rebuild contiguous form rows, retaining raw invalid input for later validation."""
    rows = [
        {field.short_name: (field.raw_data or [""])[0] for field in entry.form}
        for entry in form.occurrences
    ]
    if action == "add":
        rows.append({"scene_id": "", "duration_override_seconds": ""})
    else:
        operation, separator, index = action.partition(":")
        if (
            not separator
            or not index.isdecimal()
            or len(index) > len(str(len(rows)))
            or operation not in ("remove", "up", "down")
        ):
            abort(400)
        index = int(index)
        if not 0 <= index < len(rows):
            abort(400)
        if operation == "remove":
            rows.pop(index)
        else:
            target = index + (-1 if operation == "up" else 1)
            if not 0 <= target < len(rows):
                abort(400)
            rows[index], rows[target] = rows[target], rows[index]
    data = MultiDict(
        (key, value)
        for key, value in request.form.items()
        if not key.startswith("occurrences-")
    )
    for index, row in enumerate(rows):
        for key, value in row.items():
            data.add(f"occurrences-{index}-{key}", value)
    return SequenceForm(formdata=data)


def save_sequence(form, sequence_id):
    with database().transaction(write=True) as session:
        if sequence_id is not None:
            guided.check_advanced_edit(
                drafts(), session, sequence_id, form.edit_proof.data
            )
        memberships = []
        for entry in form.occurrences:
            scene = d.get_scene(session, entry.scene_id.data)
            if scene.layout != "single":
                raise d.DomainError(
                    "Replace or remove unsupported split occurrences before saving."
                )
            memberships.append((scene.id, entry.duration_override_seconds.data))
        fields = dict(
            name=form.name.data,
            mode=form.mode.data,
            enabled=form.enabled.data,
            memberships=memberships,
        )
        if sequence_id is None:
            try:
                selection_identity(session)
            except d.DomainError as exc:
                raise SelectionUnavailable from exc
            d.create_sequence(session, **fields)
        else:
            d.update_sequence(session, sequence_id, **fields)


STALE_EDIT = (
    "The saved Sequence, its configuration or the frame selection changed, "
    "or your review expired. Reopen Sequences and review the current configuration "
    "before editing again."
)


def scene_choices(session, form, editing):
    scenes = d.list_scenes(session)
    choices = [(0, "Choose a single Scene")] + [
        (row.id, row.name + (" — Disabled" if not row.enabled else ""))
        for row in scenes
        if row.layout == "single"
    ]
    splits = {row.id: row.name for row in scenes if row.layout != "single"}
    known = {row.id for row in scenes}
    unavailable = []
    for entry in form.occurrences:
        field = entry.scene_id
        field.choices = choices
        if editing and field.data in splits:
            label = splits[field.data] + " — Not executable in V0; replace or remove"
            field.choices = [*choices, (field.data, label)]
        elif editing and field.data and field.data not in known:
            unavailable.append(field)
    return unavailable


def deletion_review(session, sequence_id):
    try:
        return {"proof": guided.review_deletion(drafts(), session, sequence_id)}
    except guided.Selected:
        return {"selected": True}
    except guided.Conflict as exc:
        return {"reason": str(exc)}


def stored_description(session, sequence_id, form):
    """Describe only the instance still covered by this submitted review."""
    if request.method == "POST":
        try:
            guided.check_advanced_edit(
                drafts(), session, sequence_id, form.edit_proof.data
            )
        except guided.Conflict:
            return None
    active = read_playback_settings(session).active_sequence_id
    return descriptions(session, d.list_sequences(session), active)[sequence_id]


@sequences.route("/new", methods=["GET", "POST"])
@sequences.route("/<int:sequence_id>/edit", methods=["GET", "POST"])
@login_required
def edit(sequence_id=None):
    form = SequenceForm()
    original = deletion = error = None
    action = request.form.get("action", "save")
    with database().transaction() as session:
        if request.method != "POST":
            if sequence_id is None:
                form.process(data={"occurrences": [{}], "enabled": True})
            else:
                stored = sequence_data(session, existing_sequence(session, sequence_id))
                form.process(data=stored)
                deletion = deletion_review(session, sequence_id)
                try:
                    form.edit_proof.data = guided.advanced_edit_proof(
                        drafts(), session, sequence_id
                    )
                except guided.Conflict:
                    error = "Saved configuration or selection unavailable. Repair it and reopen Sequences."
        elif action != "save":
            form = change_draft(form, action)
        unavailable = scene_choices(session, form, sequence_id is not None)
        save = action == "save" and form.validate_on_submit()
        if request.method == "POST" and sequence_id is not None and not save:
            # Preserve a removed Scene on redisplay without making it a valid choice.
            for field in unavailable:
                field.choices = [
                    *field.choices,
                    (field.data, "Unavailable Scene — replace or remove"),
                ]
        if sequence_id is not None and not save:
            original = stored_description(session, sequence_id, form)
            if original is None:
                error = STALE_EDIT
    if save:
        try:
            save_sequence(form, sequence_id)
        except guided.Conflict:
            error = STALE_EDIT
        except (DatabaseError, SQLAlchemyError):
            if sequence_id is None:
                raise
            error = "Save failed. Reopen Sequences and check the saved configuration before retrying."
        except SelectionUnavailable:
            error = (
                "Current selection unavailable. Ask your administrator to repair "
                "the frame selection before saving this Sequence again."
            )
        except d.DomainError:
            error = "Sequence could not be saved. Supply at least one single Scene occurrence; replace or remove unsupported split occurrences. Check all fields and try again."
        else:
            flash("Sequence saved.", "success")
            return redirect(url_for("sequences.index"))
        if sequence_id is not None and error != STALE_EDIT:
            # The writer rolled back. Recheck before describing the stored row.
            with database().transaction() as session:
                original = stored_description(session, sequence_id, form)
                if original is None:
                    error = STALE_EDIT
    return render_template(
        "sequence_form.html",
        form=form,
        sequence_id=sequence_id,
        error=error,
        original=original,
        deletion=deletion,
    )


@sequences.post("/<int:sequence_id>/delete")
@login_required
def delete(sequence_id):
    return delete_response(sequence_id, "sequences.index")
