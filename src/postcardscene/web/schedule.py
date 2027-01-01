"""Authenticated schedule configuration; requests only read or write durable state."""

import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import login_required
from flask_wtf import FlaskForm
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.datastructures import MultiDict
from wtforms import (
    BooleanField,
    FieldList,
    Form,
    FormField,
    HiddenField,
    IntegerField,
    SelectField,
    StringField,
)
from wtforms.validators import InputRequired, NumberRange, Regexp, ValidationError

from postcardscene import playback_client
from postcardscene.operating_schedule import (
    MAX_OVERRIDE_MINUTES,
    MAX_WINDOWS,
    MODES,
    WeeklyWindow,
    clear_temporary_override,
    conflicts,
    evaluate_operating_schedule,
    get_operating_schedule,
    next_change,
    replace_operating_schedule,
    set_temporary_override,
)
from postcardscene.persistence import DatabaseError
from postcardscene.web.composition_forms import database

schedule = Blueprint("schedule", __name__, url_prefix="/schedule")
WEEKDAYS = tuple(
    enumerate(
        ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    )
)
TIME_PATTERN = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z"


def minute(value):
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


CHOICES = [(m, m.title()) for m in MODES]


class WindowForm(Form):
    mode = SelectField("Mode", choices=CHOICES)
    weekday = SelectField("Weekday", choices=WEEKDAYS, coerce=int)
    start = StringField(
        "Start (HH:MM)",
        validators=[
            Regexp(TIME_PATTERN, message="Enter a time from 00:00 to 23:59 (HH:MM).")
        ],
    )
    end = StringField(
        "End (HH:MM)",
        validators=[
            Regexp(
                TIME_PATTERN,
                message="Enter a time from 00:00 to 23:59; 00:00 means end of day.",
            )
        ],
    )

    def validate_end(self, field):
        if re.fullmatch(TIME_PATTERN, self.start.data or "") and re.fullmatch(
            TIME_PATTERN, field.data or ""
        ):
            if minute(self.start.data) == (minute(field.data) or 1440):
                raise ValidationError(
                    "Choose different times or use 00:00 twice for a full day."
                )


class ScheduleForm(FlaskForm):
    week = HiddenField()
    enabled = BooleanField("Enable weekly schedule")
    # Do not truncate submissions at max_entries: an oversized save must fail whole.
    windows = FieldList(FormField(WindowForm))

    def validate_windows(self, field):
        if len(field.entries) > MAX_WINDOWS:
            raise ValidationError(
                "Supply at most 64 weekly windows. Remove a window before saving."
            )


class OverrideForm(FlaskForm):
    authority = HiddenField()
    state = SelectField("Temporary state", choices=CHOICES)
    duration_minutes = IntegerField(
        "Duration in minutes",
        default=60,
        validators=[InputRequired(), NumberRange(min=1, max=MAX_OVERRIDE_MINUTES)],
    )


def utc_now():
    return datetime.now(UTC)


@schedule.errorhandler(DatabaseError)
@schedule.errorhandler(SQLAlchemyError)
def database_unavailable(error):
    # Avoid retrying the login DB lookup through template context processors.
    template = current_app.jinja_env.get_template("schedule_error.html")
    return template.render(url_for=url_for), 503


def change_draft(form, action):
    rows = [
        {field.short_name: (field.raw_data or [""])[0] for field in entry.form}
        for entry in form.windows
    ]
    if action == "add":
        if len(rows) >= MAX_WINDOWS:
            return (
                form,
                "Supply at most 64 weekly windows. Remove a window before adding another.",
            )
        rows.append({"mode": "presentation", "weekday": "0", "start": "", "end": ""})
    else:
        operation, separator, index = action.partition(":")
        if (
            operation != "remove"
            or not separator
            or not index.isdecimal()
            or len(index) > len(str(len(rows)))
        ):
            abort(400)
        index = int(index)
        if not 0 <= index < len(rows):
            abort(400)
        rows.pop(index)
    data = MultiDict(
        (key, value)
        for key, value in request.form.items()
        if not key.startswith("windows-")
    )
    for index, row in enumerate(rows):
        for key, value in row.items():
            data.add(f"windows-{index}-{key}", value)
    return ScheduleForm(formdata=data), None


def saved_form(snapshot):
    return ScheduleForm(
        formdata=None,
        data=dict(
            week=json.dumps(snapshot.week),
            enabled=snapshot.enabled,
            windows=[
                dict(
                    mode=w.mode,
                    weekday=w.weekday,
                    start=f"{w.start_minute // 60:02}:{w.start_minute % 60:02}",
                    end=f"{w.end_minute % 1440 // 60:02}:{w.end_minute % 60:02}",
                )
                for w in snapshot.windows
            ],
        ),
    )


def checked_identity(name):
    try:
        values = json.loads(request.form[name])
        if (
            not isinstance(values, list)
            or len(values) != (2 if name == "week" else 3)
            or type(values[0]) is not int
        ):
            abort(400)
        return tuple(values)
    except (ValueError, RecursionError):
        abort(400)


def sleep_consequence(saved, proposed, duration, status):
    now = utc_now()
    if evaluate_operating_schedule(proposed, now).mode != "sleep":
        return None
    # A fresh Sleep override always preempts, even during continuous Sleep.
    if duration is not None:
        return f"Temporary Sleep ({duration} min) ends setup immediately, including maintenance."
    if evaluate_operating_schedule(saved, now).mode == "sleep":
        if status.phase == "maintenance":
            return None
        return "Sleep remains in effect. If maintenance is active, it continues until Return or expiry. Otherwise setup may end immediately."
    if status.code == "setup" and status.phase == "ready":
        return "Switching to Sleep ends setup immediately."
    return "Switching to Sleep may end setup immediately. Check the current mode before confirming."


def sleep_authorization(*, duration=None, **changes):
    """Sample the live visit before SQLite takes the write lock."""
    submitted = request.form.get("confirm_sleep")
    if "postcardscene.visit" not in request.environ:
        if submitted is not None:
            raise ValueError("Confirm Sleep is only available in local setup.")
        return None
    status = playback_client.read_status()

    def authorize(saved):
        proposed = replace(saved, **changes)
        consequence = sleep_consequence(saved, proposed, duration, status)
        if consequence is None and submitted is None:
            return
        proposal = (request.endpoint, saved, proposed, duration, consequence)
        identity = sha256(repr(proposal).encode()).hexdigest()
        if submitted is not None:
            if consequence is None or submitted != identity:
                raise ValueError(
                    "Confirm Sleep no longer matches this action. Review your changes and try again."
                )
            return
        g.sleep_confirmation = identity
        g.sleep_consequence = consequence
        raise ValueError(consequence)

    return authorize


def summary(snapshot, now):
    baseline = evaluate_operating_schedule(snapshot, now, override_already_expired=True)
    decision = evaluate_operating_schedule(snapshot, now)
    change = next_change(snapshot, now)
    masked = (
        change
        and decision.reason == "override"
        and change[0].timestamp() < snapshot.override_until_utc
    )
    at_expiry = None
    expiry = None
    if snapshot.override_until_utc is not None:
        try:
            expiry = (
                datetime.fromtimestamp(snapshot.override_until_utc, UTC)
                .astimezone(ZoneInfo(snapshot.timezone))
                .strftime("%Y-%m-%d %H:%M:%S %Z (%z)")
            )
            at_expiry = evaluate_operating_schedule(
                snapshot, datetime.fromtimestamp(snapshot.override_until_utc, UTC)
            ).mode
        except (OverflowError, OSError, ValueError):
            expiry = f"UTC Unix seconds {snapshot.override_until_utc}"
    local = now.astimezone(ZoneInfo(snapshot.timezone))
    minute = local.hour * 60 + local.minute
    gap = snapshot.enabled and not any(
        day == local.weekday() and start <= minute < end
        for row in snapshot.windows
        for day, start, end in row.pieces()
    )
    return dict(
        expiry=expiry,
        at_expiry=at_expiry,
        gap=gap,
        local=local,
        baseline=baseline,
        decision=decision,
        change=change,
        masked=masked,
        snapshot=snapshot,
    )


def show_page(form=None, override_form=None, error=None, overlaps=()):
    snapshot = get_operating_schedule(database())
    from postcardscene.web.control import _playback

    return render_template(
        "schedule.html",
        form=form if form is not None else saved_form(snapshot),
        override_form=override_form
        if override_form is not None
        else OverrideForm(formdata=None, authority=json.dumps(snapshot.override)),
        **summary(snapshot, utc_now()),
        **_playback(database()),
        overlaps=overlaps,
        resume_authority=request.form.get("authority")
        if request.endpoint == "schedule.resume"
        else json.dumps(snapshot.override),
        error=None if g.get("sleep_confirmation") else error,
        reasons={
            "schedule_disabled": "schedule disabled",
            "schedule": "weekly schedule",
            "override": "temporary override",
        },
    )


@schedule.route("", methods=["GET", "POST"])
@login_required
def index():
    if request.method == "GET":
        return show_page()
    fields = set(request.form) - {
        "enabled",
        "csrf_token",
        "action",
        "week",
        "confirm_sleep",
    }
    if len(fields) > MAX_WINDOWS * 4:
        return show_page(error="Supply at most 64 weekly windows.")
    if fields != {
        f"windows-{i}-{key}"
        for i in range(len(fields) // 4)
        for key in ("weekday", "start", "end", "mode")
    }:
        abort(400)
    expected = checked_identity("week")
    form = ScheduleForm()
    action = request.form.get("action", "save")
    if action != "save":
        form, error = change_draft(form, action)
        return show_page(form=form, error=error)
    if form.validate_on_submit():
        windows = tuple(
            WeeklyWindow(
                entry.weekday.data,
                minute(entry.start.data),
                minute(entry.end.data) or 1440,
                entry.mode.data,
            )
            for entry in form.windows
        )
        overlaps = list(conflicts(windows))
        if overlaps:
            return show_page(
                form=form,
                overlaps=overlaps,
                error="Resolve overlapping modes before saving.",
            )
        try:
            replace_operating_schedule(
                database(),
                form.enabled.data,
                windows,
                expected=expected,
                authorize=sleep_authorization(
                    enabled=form.enabled.data, windows=windows
                ),
            )
        except ValueError as exc:
            return show_page(form=form, error=str(exc))
        flash("Schedule saved.", "success")
        return redirect(url_for("schedule.index"))
    return show_page(form=form)


@schedule.post("/override")
@login_required
def override():
    form = OverrideForm()
    if form.validate_on_submit():
        try:
            set_temporary_override(
                database(),
                form.state.data,
                form.duration_minutes.data,
                expected=checked_identity("authority"),
                clock=utc_now,
                authorize=sleep_authorization(
                    duration=form.duration_minutes.data,
                    enabled=False,
                    windows=(),
                    override_mode=form.state.data,
                    override_until_utc=2**63 - 1,
                ),
            )
        except ValueError as exc:
            return show_page(override_form=form, error=str(exc))
        if form.state.data == "sleep" and "postcardscene.visit" in request.environ:
            flash(
                "Temporary Sleep saved. Setup ends now, including maintenance.",
                "warning",
            )
        else:
            flash("Temporary override saved.", "success")
        return redirect(url_for("schedule.index"))
    return show_page(override_form=form)


@schedule.post("/resume")
@login_required
def resume():
    try:
        clear_temporary_override(
            database(),
            expected=checked_identity("authority"),
            authorize=sleep_authorization(override_mode=None, override_until_utc=None),
        )
    except ValueError as exc:
        return show_page(error=str(exc))
    flash("Temporary override cleared.", "success")
    return redirect(url_for("schedule.index"))


@schedule.before_request
def single_values():
    if request.method == "POST" and any(
        len(request.form.getlist(k)) != 1 for k in request.form
    ):
        abort(400)
