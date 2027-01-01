"""Authenticated appliance overview."""

from flask import Blueprint, current_app, render_template
from flask_login import login_required
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from postcardscene import domain, playback_client
from postcardscene.catalog import MediaCatalogState
from postcardscene.operating_schedule import get_operating_schedule
from postcardscene.persistence import DatabaseError
from postcardscene.settings import read_playback_settings
from postcardscene.status import dashboard_status
from postcardscene.web.presentation_labels import references

control = Blueprint("control", __name__)

STATES = {
    "playing": "Playing",
    "paused": "Paused",
    "sleep": "Sleep",
    "idle": "Idle",
    "loading": "Loading",
    "setup": "Playback on hold",
    "waiting": "Waiting for schedule or display",
    "saver": "Screensaver",
    "paused_saver": "Screensaver · Paused",
    "unavailable": "Playback unavailable",
    "missing": "Player status unavailable",
    "stale": "Stale player status",
}


def _outage(session, active):
    """First failed catalog result for this selection, without touching storage."""
    member, placement = domain.SequenceMembership, domain.ScenePlacement
    source, widget = domain.Source, domain.Widget
    return session.execute(
        select(source.id, source.name)
        .select_from(member)
        .join(placement, placement.scene_id == member.scene_id)
        .join(widget, widget.id == placement.widget_id)
        .join(source, source.id == widget.source_id)
        .join(MediaCatalogState, MediaCatalogState.source_id == source.id)
        .where(
            member.sequence_id == active,
            source.enabled,
            MediaCatalogState.last_result.in_(("unavailable", "error")),
        )
        .order_by(member.position, placement.position)
        .limit(1)
    ).first()


def _playback(database):
    try:
        with database.transaction() as session:
            active = read_playback_settings(session).active_sequence_id
            sequence = domain.Sequence
            sequences = session.execute(
                select(sequence.id, sequence.instance, sequence.name, sequence.enabled)
            ).all()
            selected = next((row for row in sequences if row.id == active), None)
            outage = _outage(session, active) if selected else None
    except (DatabaseError, SQLAlchemyError):
        return dict(selection_error=True)
    # No socket waits inside the read transaction. Only an immutable instance
    # can associate an observation with a saved name after a selection change.
    sample = playback_client.read_status()
    refs = references(row.instance for row in sequences)
    labels = {row.instance: f"{row.name} · {refs[row.instance]}" for row in sequences}
    return dict(
        selection_error=active is not None and not selected,
        selected=labels[selected.instance] if selected else None,
        disabled=selected and not selected.enabled,
        outage=outage,
        sample=sample,
        state=STATES[sample.code],
        observed=labels.get(sample.instance),
        different=sample.instance
        and (not selected or sample.instance != selected.instance),
    )


@control.get("/")
@login_required
def index():
    database = current_app.extensions["postcardscene.database"]
    from postcardscene.web.schedule import summary, utc_now

    try:
        schedule = summary(get_operating_schedule(database), utc_now())
    except (DatabaseError, SQLAlchemyError):
        schedule = {}
    return render_template(
        "index.html",
        status=dashboard_status(database),
        **schedule,
        **_playback(database),
    )
