"""Authenticated application settings form over shared persistence."""

from flask import (
    Blueprint,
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
from wtforms import HiddenField, IntegerField, SelectField, StringField
from wtforms.validators import InputRequired, NumberRange, ValidationError

from postcardscene import domain as d
from postcardscene.guided_photos import activate_option, selection_option
from postcardscene.persistence import DatabaseError
from postcardscene.settings import (
    read_playback_settings,
    set_default_scene_dwell,
    set_timezone,
    validate_timezone,
)
from postcardscene.web.presentation_labels import descriptions
from postcardscene.web.presentations import drafts

settings = Blueprint("settings", __name__)


class SettingsForm(FlaskForm):
    original_zone = HiddenField()
    original_timeout = HiddenField()
    inactivity_minutes = IntegerField(
        "Local inactivity timeout (minutes)",
        validators=[InputRequired(), NumberRange(min=1, max=35791394)],
    )
    timezone = StringField(
        "Application timezone",
        validators=[
            InputRequired(
                message="Enter an IANA timezone, such as Europe/Athens or UTC."
            )
        ],
    )

    def validate_timezone(self, field):
        try:
            validate_timezone(field.data)
        except ValueError as error:
            raise ValidationError(str(error)) from error


class ActiveSequenceForm(FlaskForm):
    active_sequence_id = SelectField(
        "Active Sequence", validate_choice=False, validators=[InputRequired()]
    )

    def populate_choices(self, book, session, active):
        field = self.active_sequence_id
        self.saved_selection = "Current selection unavailable"
        field.choices = []
        field.data = ""
        sequences = d.list_sequences(session)
        labels = descriptions(session, sequences, active)
        for row in [None, *sequences]:
            identity = row.id if row else None
            if row and identity != active and d.rich_sequence(session, identity):
                continue
            try:
                option = selection_option(book, session, identity)
            except d.DomainError:
                # A damaged graph cannot authorize selection. Leave other
                # settings usable without implying that the player is Idle.
                continue
            label = (
                "None / Idle"
                if row is None
                else f"{labels[identity].reference} · {row.name}"
                + (" — Disabled" if not row.enabled else "")
                + f" · {labels[identity].summary}"
                + (" · Selected" if identity == active else "")
            )
            field.choices.append((option, label))
            if identity == active:
                self.saved_selection = label
                field.data = option
        if not field.data:
            field.choices.insert(
                0, ("", "Current selection unavailable", {"disabled": True})
            )


class DwellForm(FlaskForm):
    default_scene_dwell_seconds = IntegerField(
        "Fallback Scene dwell in seconds",
        validators=[InputRequired(), NumberRange(min=1, max=86400)],
    )


@settings.route("/settings", methods=["GET", "POST"])
@settings.post("/settings/active-sequence", endpoint="active_sequence")
@settings.post("/settings/default-dwell", endpoint="default_dwell")
@login_required
def index():
    database = current_app.extensions["postcardscene.database"]
    form = SettingsForm()
    active_form = ActiveSequenceForm()
    dwell_form = DwellForm()
    error = None
    saved_timezone = None
    saved_timeout = None
    playback = None
    try:
        book = drafts()
        if (
            request.endpoint == "settings.active_sequence"
            and active_form.validate_on_submit()
        ):
            try:
                activate_option(book, active_form.active_sequence_id.data)
            except ValueError:
                active_form.active_sequence_id.errors.append(
                    "The presentation or selection changed. Review the current options and choose again."
                )
            else:
                flash("Active selection saved.")
                return redirect(url_for("settings.index"))
        elif (
            request.endpoint == "settings.default_dwell"
            and dwell_form.validate_on_submit()
        ):
            set_default_scene_dwell(
                database, dwell_form.default_scene_dwell_seconds.data
            )
            flash("Fallback dwell saved.")
            return redirect(url_for("settings.index"))
        elif request.endpoint == "settings.index" and form.validate_on_submit():
            try:
                set_timezone(
                    database,
                    form.timezone.data,
                    expected=form.original_zone.data or "",
                    inactivity_minutes=form.inactivity_minutes.data,
                    expected_timeout=form.original_timeout.data or "",
                )
            except ValueError as exc:
                form.timezone.errors.append(str(exc))
            else:
                flash("Settings saved.")
                return redirect(url_for("settings.index"))
        from postcardscene.operating_schedule import get_operating_schedule

        saved = get_operating_schedule(database)
        saved_timezone = saved.timezone
        saved_timeout = saved.inactivity_minutes
        if request.endpoint != "settings.index" or request.method == "GET":
            form.timezone.data = saved_timezone
            form.original_zone.data = saved_timezone
            form.inactivity_minutes.data = saved_timeout
            form.original_timeout.data = str(saved_timeout)
        with database.transaction() as session:
            playback = read_playback_settings(session)
            active_form.populate_choices(book, session, playback.active_sequence_id)
        if request.endpoint != "settings.default_dwell":
            dwell_form.default_scene_dwell_seconds.data = (
                playback.default_scene_dwell_seconds
            )
    except (DatabaseError, SQLAlchemyError):
        error = "Settings could not be loaded or saved. Check database health and try again."
    return render_template(
        "settings.html",
        saved_timezone=saved_timezone,
        saved_timeout=saved_timeout,
        playback=playback,
        form=form,
        active_form=active_form,
        dwell_form=dwell_form,
        error=error,
    ), 503 if error else 200
