"""Authenticated display policy and read-only local panel status."""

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
from wtforms import IntegerField, RadioField
from wtforms.validators import InputRequired, NumberRange

from postcardscene import panel_client
from postcardscene.persistence import DatabaseError
from postcardscene.settings import (
    get_display_power_settings,
    set_display_power_settings,
)

display = Blueprint("display", __name__)


class DisplayForm(FlaskForm):
    display_power_backend = RadioField(
        "Draft power mode",
        validators=[InputRequired()],
        choices=[
            ("auto", "Automatic"),
            ("cec", "HDMI-CEC"),
            ("ddc", "DDC/CI"),
            ("signal", "HDMI signal only"),
            ("signal_cec", "HDMI signal + CEC wake"),
        ],
    )
    display_wake_delay_seconds = IntegerField(
        "Wake delay seconds", validators=[InputRequired(), NumberRange(min=0, max=30)]
    )
    maximum_static_dwell_seconds = IntegerField(
        "Maximum static dwell seconds",
        validators=[InputRequired(), NumberRange(min=300, max=14400)],
    )


@display.route("/display", methods=["GET", "POST"])
@login_required
def index():
    database = current_app.extensions["postcardscene.database"]
    form = DisplayForm()
    error = None
    policy = None
    try:
        if form.validate_on_submit():
            set_display_power_settings(
                database,
                form.display_power_backend.data,
                form.display_wake_delay_seconds.data,
                form.maximum_static_dwell_seconds.data,
            )
            flash("Display policy saved.")
            return redirect(url_for("display.index"))
        policy = get_display_power_settings(database)
        if request.method == "GET":
            form = DisplayForm(obj=policy)
    except (DatabaseError, SQLAlchemyError):
        error = "Display policy could not be loaded or saved. Check database health and try again."
    saver = None
    from .connections import secure

    if not error and secure():
        from sqlalchemy import select

        from postcardscene import domain
        from postcardscene import saver as utility
        from postcardscene.settings import ApplicationSettings

        try:
            with database.transaction() as db:
                saver = utility.snapshot(db)
                saver["zone"] = db.get(ApplicationSettings, 1).timezone
                from .data_sources import options

                saver["panels"] = options(db)
                saver["choices"] = [
                    item
                    for source in db.scalars(
                        select(domain.Source)
                        .where(domain.Source.kind == "weather")
                        .order_by(domain.Source.name)
                    )
                    if (item := utility.describe(db, source))["binding"]
                ]
        except (ValueError, DatabaseError, SQLAlchemyError):
            error = "Screensaver settings could not be loaded. Check database health and reload."
    live = panel_client.read_status()
    return render_template(
        "display.html",
        form=form,
        policy=policy,
        live=live,
        saver=saver,
        error=error,
    ), 503 if error else 200
