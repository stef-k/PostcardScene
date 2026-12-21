"""Saved Sequence identity independent of guided eligibility and runtime state."""

import hashlib
import json

from sqlalchemy import func, select

from postcardscene import domain as d
from postcardscene.settings import read_playback_settings


def _dependencies(session, identity):
    # Traverse each shared dependency once, even for repeated occurrences.
    member = d.SequenceMembership
    placement = d.ScenePlacement
    scenes = select(member.scene_id).where(member.sequence_id == identity)
    widgets = select(placement.widget_id).where(placement.scene_id.in_(scenes))
    sources = select(d.Widget.source_id).where(d.Widget.id.in_(widgets))
    missing_widget = widgets.where(placement.widget_id.not_in(select(d.Widget.id)))
    if session.scalar(missing_widget.limit(1)) is not None:
        raise d.DomainError("Missing widget dependency.")
    missing_source = sources.where(d.Widget.source_id.not_in(select(d.Source.id)))
    if session.scalar(missing_source.limit(1)) is not None:
        raise d.DomainError("Missing source dependency.")
    yield d.Scene, d.Scene.id.in_(scenes), (d.Scene.id,)
    yield (
        placement,
        placement.scene_id.in_(scenes),
        (placement.scene_id, placement.position),
    )
    yield d.Widget, d.Widget.id.in_(widgets), (d.Widget.id,)
    photo = d.WidgetPhoto
    yield photo, photo.widget_id.in_(widgets), (photo.widget_id, photo.relative_path)
    yield d.Source, d.Source.id.in_(sources), (d.Source.id,)


def _single_video_scenes(identity):
    # Only the canonical single placement has runtime timing semantics.
    placement = d.ScenePlacement
    member = d.SequenceMembership
    scenes = select(member.scene_id).where(member.sequence_id == identity)
    return (
        select(placement.scene_id)
        .join(d.Widget, placement.widget_id == d.Widget.id)
        .where(placement.scene_id.in_(scenes))
        .group_by(placement.scene_id)
        .having(
            func.count() == 1,
            func.min(placement.position) == 0,
            func.min(placement.region) == "main",
            func.min(placement.widget_id) > 0,
            func.min(d.Widget.kind) == "video",
        )
    )


def selection_identity(session):
    """Distinguish Idle from a selection, including same-ID recreation."""
    active = read_playback_settings(session).active_sequence_id
    return (
        None if active is None else (active, d.get_sequence(session, active).instance)
    )


def saved_baseline(session, identity):
    """Fingerprint stored configuration in the caller's read or writer snapshot.

    Version 1 hashes newline-delimited JSON records. The dependency tables
    contain only configuration. Revisit the version when their schema changes.
    """
    target = d.get_sequence(session, identity)
    settings = read_playback_settings(session)
    selection = selection_identity(session)
    digest = hashlib.sha256()

    def record(*values):
        line = json.dumps(
            values, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        digest.update((line + "\n").encode("ascii"))

    record(
        1,
        target.id,
        target.instance,
        target.name,
        target.mode,
        target.enabled,
        selection,
    )
    member = d.SequenceMembership
    occurrences = (
        select(
            member.id,
            member.position,
            member.scene_id,
            member.duration_override_seconds,
            d.Scene.id,
            d.Scene.duration_seconds,
            (d.Scene.layout == "single")
            & d.Scene.id.in_(_single_video_scenes(identity)),
        )
        .outerjoin(d.Scene, member.scene_id == d.Scene.id)
        .where(member.sequence_id == identity)
        .order_by(member.position)
    )
    for key, position, scene, override, scene_id, duration, video in session.execute(
        occurrences
    ):
        if scene_id is None:
            raise d.DomainError("Missing scene dependency.")
        inherited = (
            settings.default_scene_dwell_seconds
            if override is None and duration is None and not video
            else None
        )
        record("occurrence", key, position, scene, override, inherited)
    for model, condition, order in _dependencies(session, identity):
        rows = select(model.__table__).where(condition).order_by(*order)
        for row in session.execute(rows).mappings():
            record(model.__tablename__, dict(row))
    return target.id, target.instance, digest.hexdigest()
