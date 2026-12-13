"""One-folder presentations over ordinary composition and playback settings."""

from dataclasses import dataclass

from sqlalchemy import select

from postcardscene import domain as d
from postcardscene.catalog import MediaCatalogState, MediaItem
from postcardscene.catalog_requests import queue_catalog_refresh
from postcardscene.image_selection import (
    _eligible_images,
    list_selected_images,
    validate_image_configuration,
)
from postcardscene.photo_picks import MAX_CANDIDATES, MAX_EDITOR_PICKS
from postcardscene.playback_configuration import (
    Eligibility,
    _read_scene,
    _read_sequence,
)
from postcardscene.settings import read_playback_settings


@dataclass(frozen=True)
class Choices:
    name: str
    path: str
    recursive: bool
    fit: str
    dwell: int
    mode: str
    picks: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Presentation:
    id: int
    source_id: int
    widget_id: int
    choices: Choices


def presentation(session, sequence):
    """Copy the effective values of a supported enabled composition."""
    status, snapshot = _read_sequence(session, sequence.id)
    if status != Eligibility.READY or len(snapshot.memberships) != 1:
        return None
    member = snapshot.memberships[0]
    status, scene = _read_scene(session, member.scene_id)
    if status != Eligibility.READY:
        return None
    widget = d.get_widget(session, scene.widget_id)
    if not widget.enabled or widget.kind != "image" or not widget.source_id:
        return None
    source = d.get_source(session, widget.source_id)
    if not source.enabled or source.kind != "local_directory":
        return None
    config = source.configuration
    if (
        type(config) is not dict
        or set(config) != {"path", "recursive"}
        or type(config["path"]) is not str
        or type(config["recursive"]) is not bool
    ):
        return None
    try:
        fit = validate_image_configuration(widget.kind, widget.configuration)["fit"]
    except ValueError:
        return None
    dwell = (
        member.duration_override_seconds
        or scene.duration_seconds
        or read_playback_settings(session).default_scene_dwell_seconds
    )
    choices = Choices(
        sequence.name,
        config["path"],
        config["recursive"],
        fit,
        dwell,
        sequence.mode,
        d.photo_picks(session, widget),
    )
    if choices.picks and len(choices.picks) > MAX_EDITOR_PICKS:
        return None
    return Presentation(sequence.id, source.id, widget.id, choices)


def _ready(state):
    return (
        state
        and not state.refresh_pending
        and not state.interrupted
        and state.last_result == "ready"
    )


def preparation(session, saved):
    """Return a bounded freshness snapshot or an actionable reason to wait."""
    state = session.get(MediaCatalogState, saved.source_id)
    if state and state.refresh_pending:
        return (
            "Preparing photos. Check again shortly. If this persists, check the runtime.",
            (),
            (),
        )
    if not _ready(state):
        return (
            "Check folder access and refresh the folder under Advanced → Sources.",
            (),
            (),
        )
    picks = saved.choices.picks
    limit = MAX_EDITOR_PICKS if picks is not None else MAX_CANDIDATES
    selected, _ = list_selected_images(session, saved.widget_id, limit=limit)
    unavailable = set(picks or ()) - {item.relative_path for item in selected}
    if not selected:
        if saved.choices.picks is not None:
            return (
                "No eligible picks. Restore missing or renamed photos at their original names and refresh under Advanced → Sources.",
                (),
                unavailable,
            )
        return (
            "No eligible photos. Add supported images and refresh under Advanced → Sources.",
            (),
            (),
        )
    return (
        None,
        tuple(
            (item.relative_path, item.size_bytes, item.mtime_ns) for item in selected
        ),
        unavailable,
    )


def _folder(session, choices, item):
    config = dict(path=choices.path, recursive=choices.recursive)
    relative, size, modified = item
    # Reuse only a ready catalog that already contains a fresh sampled photo.
    matches = select(d.Source).where(
        d.Source.enabled,
        d.Source.kind == "local_directory",
        d.Source.configuration["path"].as_string() == choices.path,
        d.Source.configuration["recursive"].as_boolean() == choices.recursive,
    )
    for source in session.scalars(matches.order_by(d.Source.id).limit(8)):
        if (
            source.configuration != config
            or source.configuration["recursive"] is not choices.recursive
        ):
            continue
        if not _ready(session.get(MediaCatalogState, source.id)):
            continue
        eligible = _eligible_images(source.id).where(
            MediaItem.relative_path == relative,
            MediaItem.size_bytes == size,
            MediaItem.mtime_ns == modified,
        )
        if session.scalar(eligible):
            return source.id
    source = d.create_source(
        session, name=choices.name, kind="local_directory", configuration=config
    )
    queue_catalog_refresh(session, source.id)
    return source.id


def save_inactive(database, choices, item):
    """Commit a complete copy and any required refresh as one unit."""
    with database.transaction(write=True) as session:
        source_id = _folder(session, choices, item)
        widget = d.create_widget(
            session,
            name=choices.name,
            kind="image",
            configuration={"fit": choices.fit},
            source_id=source_id,
        )
        if choices.picks is not None:
            d.set_photo_picks(session, widget.id, choices.picks)
        scene = d.create_scene(
            session,
            name=choices.name,
            layout="single",
            placements=[("main", widget.id)],
            duration_seconds=choices.dwell,
        )
        return d.create_sequence(
            session,
            name=choices.name,
            mode=choices.mode,
            memberships=[(scene.id, None)],
        ).id
