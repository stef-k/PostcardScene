"""Authenticated complete Sequence configuration; draft ordering never writes."""

import re

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import login_required
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.datastructures import MultiDict
from wtforms import FieldList, Form, FormField, HiddenField, IntegerField, SelectField
from wtforms.validators import NumberRange, Optional, ValidationError
from wtforms.widgets import TextInput

from postcardscene import domain as d
from postcardscene import guided_photos as guided
from postcardscene.persistence import DatabaseError
from postcardscene.saved_configuration import selection_identity
from postcardscene.settings import read_playback_settings
from postcardscene.web.composition_forms import (
    NamedForm,
    database,
    database_error,
    readable_scene,
    scene_label,
)
from postcardscene.web.presentation_labels import descriptions
from postcardscene.web.presentations import delete_response, drafts

sequences = Blueprint("sequences", __name__, url_prefix="/sequences")
sequences.register_error_handler(DatabaseError, database_error)
sequences.register_error_handler(SQLAlchemyError, database_error)


class SelectionUnavailable(d.DomainError):
    """Creation could accidentally activate the new Sequence."""


class ReviewedChoice(SelectField):
    """Render submitted text verbatim, but validate only against real options."""

    def pre_validate(self, form):
        if self.data not in self.allowed:
            raise ValidationError(self.message)

    def options(self, allowed, message, placeholder=None, recovery=None):
        self.allowed = allowed
        self.message = message
        self.choices = list(allowed.items())
        if placeholder:
            self.choices.insert(0, ("0", placeholder))
        if self.data not in allowed and not (placeholder and self.data == "0"):
            value = self.data or ""
            self.data = value
            label = (
                recovery
                or f"Invalid {self.label.text} · {value or 'Missing'} · Choose again"
            )
            self.choices.append((value, label))


class OccurrenceForm(Form):
    scene_id = ReviewedChoice("Scene")
    duration_override_seconds = IntegerField(
        "Duration override in seconds (optional)",
        widget=TextInput(),
        render_kw={"inputmode": "numeric"},
        validators=[Optional(), NumberRange(min=1, max=86400)],
    )


class SequenceForm(NamedForm):
    edit_proof = HiddenField(default="")
    mode = ReviewedChoice("Mode")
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
                name=scene_label(scene)
                if scene
                else f"Scene {row.scene_id} · Unavailable",
                layout=scene.layout if scene else "Unavailable",
                rich=scene is not None and scene.execution == "rich",
                enabled=scene.enabled if scene else False,
                readable=scene is not None and readable_scene(scene),
            )
            for row in d.list_sequence_memberships(session, sequence.id)
            for scene in [session.get(d.Scene, row.scene_id)]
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
        book = drafts()
        for row in rows:
            if any(item["rich"] for item in row["occurrences"]):
                try:
                    row["proof"] = guided.advanced_edit_proof(book, session, row["id"])
                    if row["id"] != active:
                        row["delete"] = guided.review_deletion(book, session, row["id"])
                except guided.Conflict:
                    row["damaged"] = True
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
        rows.append({"scene_id": "0", "duration_override_seconds": ""})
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
        book = drafts()
        if sequence_id is not None:
            guided.check_advanced_edit(book, session, sequence_id, form.edit_proof.data)
        else:
            book.owner(session)
        checked = {}
        memberships = []
        for entry in form.occurrences:
            choice = entry.scene_id.data
            identity = int(choice.partition(".")[0])
            if identity not in checked:
                try:
                    checked[identity] = guided.scene_choice(book, session, identity)
                except d.DomainError:
                    checked[identity] = None
            if choice != checked[identity]:
                entry.scene_id.data = "invalid:" + choice
                continue
            memberships.append((identity, entry.duration_override_seconds.data))
        if len(memberships) != len(form.occurrences):
            raise d.DomainError("Scene changed.")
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


def configure_choices(session, form):
    form.mode.options(
        {"ordered": "Ordered", "shuffle": "Shuffle"}, "Choose Ordered or Shuffle."
    )
    scenes = d.list_scenes(session)
    book = drafts()
    singles = {}
    tokens = {}
    for row in scenes:
        if (
            row.execution != "legacy"
            or row.layout != "single"
            or not readable_scene(row)
            or row.id <= 0
        ):
            continue
        try:
            token = guided.scene_choice(book, session, row.id)
        except d.DomainError:
            continue
        tokens[str(row.id)] = token
        singles[token] = scene_label(row)
    splits = {str(row.id): scene_label(row) for row in scenes if row.layout != "single"}
    for entry in form.occurrences:
        field = entry.scene_id
        if request.method == "GET":
            field.data = tokens.get(field.data, field.data)
        split = splits.get(field.data)
        recovery = None
        if split:
            recovery = f"{split} · Not executable in V0 · Replace or remove"
        elif field.data not in singles:
            # Even restoring the old configuration must not promote a rejected token.
            stale = re.fullmatch(
                r"(?:invalid:)?([0-9]+)\.[a-f0-9]{64}", field.data or ""
            )
            if stale:
                field.data = "invalid:" + field.data.removeprefix("invalid:")
                recovery = f"Invalid Scene · {stale[1]} · Choose again"
        field.options(
            singles,
            "Please replace or remove unsupported split occurrences."
            if split
            else "Choose an available single Scene or remove this occurrence.",
            "Choose a single Scene",
            recovery,
        )


def focus_invalid(form):
    controls = [form.name, form.mode]
    for entry in form.occurrences:
        controls.extend([entry.scene_id, entry.duration_override_seconds])
    for control in controls:
        if control.errors:
            control.render_kw = {**(control.render_kw or {}), "autofocus": True}
            return


def deletion_review(session, sequence_id):
    try:
        return {"proof": guided.review_deletion(drafts(), session, sequence_id)}
    except guided.Selected:
        return {"selected": True}
    except guided.Conflict as exc:
        return {"reason": str(exc)}


def initial_review(session, sequence_id, form):
    """Only a fresh GET may issue edit or deletion authority."""
    if sequence_id is None:
        form.process(
            data={
                "occurrences": [{"scene_id": "0"}],
                "enabled": True,
                "mode": "ordered",
            }
        )
        return None, None
    stored = sequence_data(session, existing_sequence(session, sequence_id))
    form.process(data=stored)
    if any(not row["readable"] for row in stored["occurrences"]):
        return (
            None,
            "Scene details unavailable. Repair the saved configuration and reopen Sequences.",
        )
    deletion = deletion_review(session, sequence_id)
    try:
        form.edit_proof.data = guided.advanced_edit_proof(
            drafts(), session, sequence_id
        )
    except guided.Conflict:
        return (
            deletion,
            "Saved configuration or selection unavailable. Repair it and reopen Sequences.",
        )
    return deletion, None


def stored_description(session, sequence_id, form):
    """Describe only the instance still covered by this submitted review."""
    if request.method == "POST":
        try:
            guided.check_advanced_edit(
                drafts(), session, sequence_id, form.edit_proof.data
            )
        except guided.Conflict:
            return None, False
    active = read_playback_settings(session).active_sequence_id
    labels = descriptions(session, d.list_sequences(session), active)
    return labels[sequence_id], active == sequence_id


@sequences.route("/new", methods=["GET", "POST"])
@sequences.route("/<int:sequence_id>/edit", methods=["GET", "POST"])
@login_required
def edit(sequence_id=None):
    form = SequenceForm()
    original = deletion = error = None
    selected = False
    action = request.form.get("action", "save")
    with database().transaction() as session:
        if request.method != "POST":
            deletion, error = initial_review(session, sequence_id, form)
        elif action != "save":
            form = change_draft(form, action)
        configure_choices(session, form)
        submitted = action == "save" and request.method == "POST"
        save = submitted and form.validate() and bool(form.occurrences)
        if sequence_id is not None and not form.edit_proof.data:
            save = False
            error = error or STALE_EDIT
        if sequence_id is not None and not save and not error:
            original, selected = stored_description(session, sequence_id, form)
            if original is None:
                error = STALE_EDIT
    if save:
        try:
            save_sequence(form, sequence_id)
        except guided.Conflict:
            error = STALE_EDIT
        except (DatabaseError, SQLAlchemyError):
            error = "Save failed. Reopen Sequences and check the saved configuration before retrying."
        except SelectionUnavailable:
            error = (
                "Current selection unavailable. Ask your administrator to repair "
                "the frame selection before saving this Sequence again."
            )
        except d.DomainError:
            error = (
                "Sequence could not be saved. Review changed Scenes and choose again."
            )
            with database().transaction() as session:
                configure_choices(session, form)
                if not form.validate():
                    error = None
        else:
            flash("Sequence saved.", "success")
            return redirect(url_for("sequences.index"))
        if sequence_id is not None and error != STALE_EDIT:
            # The writer rolled back. Recheck before describing the stored row.
            with database().transaction() as session:
                original, selected = stored_description(session, sequence_id, form)
                if original is None:
                    error = STALE_EDIT
    if form.name.raw_data:
        form.name.data = form.name.raw_data[0]
    if submitted and not error and form.occurrences:
        focus_invalid(form)
    return render_template(
        "sequence_form.html",
        selected=selected,
        empty_save=submitted and not error and not form.occurrences,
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


@sequences.post("/<int:sequence_id>/availability")
@login_required
def availability(sequence_id):
    book = drafts()
    try:
        with database().transaction(write=True) as session:
            guided.check_advanced_edit(
                book, session, sequence_id, request.form.get("proof")
            )
            row = existing_sequence(session, sequence_id)
            if not d.rich_sequence(session, sequence_id):
                abort(409)
            members = d.list_sequence_memberships(session, sequence_id)
            d.update_sequence(
                session,
                sequence_id,
                name=row.name,
                mode=row.mode,
                enabled=not row.enabled,
                memberships=[
                    (m.scene_id, m.duration_override_seconds) for m in members
                ],
            )
    except d.DomainError as exc:
        flash(str(exc), "warning")
    else:
        flash(
            "Availability saved. Use Presentations to review Show on frame.", "success"
        )
    return redirect(url_for(".index"))
