"""Photo presentations over ordinary composition and playback settings."""

from dataclasses import dataclass
from enum import Enum
from itertools import batched
from time import monotonic

from sqlalchemy import select

from postcardscene import domain as d
from postcardscene.catalog import MediaCatalogState, MediaItem
from postcardscene.catalog_requests import queue_catalog_refresh
from postcardscene.image_selection import (
    _eligible_images,
    list_selected_images,
    validate_image_configuration,
)
from postcardscene.photo_groups import (
    MAX_GROUPS,
    MAX_TOTAL_PICKS,
    Folder,
    Group,
    mounted_conflicts,
    ready,
    review_groups,
)
from postcardscene.photo_picks import CHECK_BATCH
from postcardscene.playback_configuration import (
    Eligibility,
    _read_scene,
    _read_sequence,
)
from postcardscene.saved_configuration import saved_baseline, selection_identity
from postcardscene.settings import read_playback_settings, select_sequence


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
    kind: str
    membership_id: int
    scene_id: int
    instance: str

    @property
    def group(self):
        choices = self.choices
        folder = Folder(
            self.source_id, self.kind, choices.path, choices.recursive, self.instance
        )
        return Group(folder, choices.picks)


class MissingDependency(Enum):
    SCENE = "Scene"
    WIDGET = "Widget"
    SOURCE = "Source"

    @property
    def guidance(self):
        return (
            f"Presentation unavailable. A {self.value} is missing. "
            "Ask your administrator to repair this presentation."
        )


def _read_group(session, sequence, member):
    status, scene = _read_scene(session, member.scene_id)
    if status == Eligibility.SCENE_MISSING:
        return MissingDependency.SCENE
    if status != Eligibility.READY or scene.execution != "legacy":
        return None
    widget = session.get(d.Widget, scene.widget_id)
    if widget is None:
        return MissingDependency.WIDGET
    if not widget.enabled or widget.kind != "image" or not widget.source_id:
        return None
    source = session.get(d.Source, widget.source_id)
    if source is None:
        return MissingDependency.SOURCE
    if not source.enabled or source.kind not in (
        "local_directory",
        "mounted_directory",
    ):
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
    return Presentation(
        sequence.id,
        source.id,
        widget.id,
        choices,
        source.kind,
        member.id,
        scene.id,
        source.instance,
    )


@dataclass(frozen=True)
class Prepared:
    saved: Presentation
    reason: str | None
    candidates: tuple[tuple[str, int, int], ...]
    unavailable: tuple[str, ...]


@dataclass(frozen=True)
class Review:
    id: int
    active: int | None
    groups: tuple[Prepared, ...]
    baseline: tuple[int, str, str]

    @property
    def reason(self):
        return next((g.reason for g in self.groups if g.reason), None)


def review_saved(session, identity):
    """Only a complete review can authorize saved actions."""
    result = inspect_saved(session, identity)
    return result if isinstance(result, Review) else None


def inspect_saved(session, identity) -> Review | MissingDependency | None:
    """Snapshot every occurrence and candidate, including missing choices."""
    status, snapshot = _read_sequence(session, identity, limit=MAX_GROUPS + 1)
    if status != Eligibility.READY or len(snapshot.memberships) > MAX_GROUPS:
        return None
    sequence = d.get_sequence(session, identity)
    groups = []
    total = 0
    for member in snapshot.memberships:
        saved = _read_group(session, sequence, member)
        if not isinstance(saved, Presentation):
            return saved
        total += len(saved.choices.picks or ())
        if total > MAX_TOTAL_PICKS:
            return None
        groups.append(Prepared(saved, *preparation(session, saved)))
    if mounted_conflicts(session, [item.saved.group for item in groups]):
        return None
    try:
        baseline = saved_baseline(session, sequence.id)
    except d.DomainError:
        # A dangling selection or incomplete graph cannot authorize a review.
        return None
    return Review(
        sequence.id,
        read_playback_settings(session).active_sequence_id,
        tuple(groups),
        baseline,
    )


def _candidates(session, saved):
    if saved.choices.picks is None:
        return list_selected_images(session, saved.widget_id, limit=CHECK_BATCH)[0]
    # Correlate one unique Source/path probe per pick. Paging the orientation
    # index instead can scan the entire library for each missing member.
    eligible_id = (
        _eligible_images(saved.source_id)
        .with_only_columns(MediaItem.id)
        .where(MediaItem.relative_path == d.WidgetPhoto.relative_path)
        .correlate(d.WidgetPhoto)
        .scalar_subquery()
    )
    ids = (
        select(eligible_id)
        .select_from(d.WidgetPhoto)
        .where(d.WidgetPhoto.widget_id == saved.widget_id)
    )
    return session.scalars(
        select(MediaItem).where(MediaItem.id.in_(ids)).order_by(MediaItem.id)
    ).all()


def preparation(session, saved):
    """Return a bounded freshness snapshot or an actionable reason to wait."""
    state = session.get(MediaCatalogState, saved.source_id)
    if state and state.refresh_pending:
        return (
            "Preparing photos. Check again shortly. If this persists, check the runtime.",
            (),
            (),
        )
    if not ready(state):
        return (
            "Check folder access and refresh the folder under Advanced → Sources.",
            (),
            (),
        )
    picks = saved.choices.picks
    selected = _candidates(session, saved)
    eligible = {item.relative_path for item in selected}
    unavailable = tuple(name for name in picks or () if name not in eligible)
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
        if not ready(session.get(MediaCatalogState, source.id)):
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
        return _compose(
            session,
            choices.name,
            choices.fit,
            choices.dwell,
            choices.mode,
            [(source_id, choices.picks)],
        )


def save_groups(database, selection, policy, *, name, fit, dwell, mode):
    """Commit only the reviewed consolidation. Clone pending or stale Sources."""
    with database.transaction(write=True) as session:
        if review_groups(session, selection.submitted, policy) != selection:
            raise d.DomainError("Folder coverage changed. Review the selection again.")
        return compose_groups(
            session, selection.groups, name=name, fit=fit, dwell=dwell, mode=mode
        )


def compose_groups(session, groups, *, name, fit, dwell, mode, refresh=(), target=None):
    """Write already resolved groups inside the caller's serialized transaction."""
    sources = {}
    for group in groups:
        folder = group.folder
        if folder in sources:
            continue
        identity = folder.source_id
        if (
            identity is None
            or folder in refresh
            or not ready(session.get(MediaCatalogState, identity))
        ):
            source = d.create_source(
                session,
                name=name,
                kind=folder.kind,
                configuration=dict(path=folder.path, recursive=folder.recursive),
            )
            identity = source.id
            queue_catalog_refresh(session, identity)
        sources[folder] = identity
    members = [(sources[g.folder], g.picks) for g in groups]
    return _compose(session, name, fit, dwell, mode, members, target=target)


def _compose(session, name, fit, dwell, mode, members, *, target=None):
    if target is None:
        # A dangling selection could otherwise resolve to the ID SQLite allocates.
        selection_identity(session)
    configuration = validate_image_configuration("image", {"fit": fit})
    occurrences = []
    for source_id, picks in members:
        widget = d.create_widget(
            session,
            name=name,
            kind="image",
            configuration=configuration,
            source_id=source_id,
        )
        if picks is not None:
            d.set_photo_picks(session, widget.id, picks)
        scene = d.create_scene(
            session,
            name=name,
            layout="single",
            placements=[("main", widget.id)],
            duration_seconds=dwell,
        )
        occurrences.append((scene.id, None))
    if target is not None:
        return d.update_sequence(
            session, target, name=name, mode=mode, memberships=occurrences, enabled=True
        ).id
    return d.create_sequence(session, name=name, mode=mode, memberships=occurrences).id


UNSUPPORTED_BATCH = object()


class ConfirmationError(ValueError):
    """An incomplete or failed external check. Never proceed to another batch."""

    index: int | None = None


def check_batch(read_photos, client, saved, batch, deadline):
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


def activate_review(database, review, check_batch, *, deadline=None, authorize=None):
    """Require one fresh identity per group within a shared five-second budget.

    The storage adapter returns a matched triple, None for missing candidates
    or UNSUPPORTED_BATCH for undecodable media. Other failures must raise
    ConfirmationError. The adapter must enforce the supplied deadline.
    """
    if deadline is None:
        deadline = monotonic() + 5
    if review.reason or not review.groups:
        raise ConfirmationError("invalid")
    with database.transaction() as session:
        if authorize:
            authorize(session)
        if review_saved(session, review.id) != review:
            raise ConfirmationError("changed")
    if monotonic() >= deadline:
        raise ConfirmationError("timeout")
    for index, group in enumerate(review.groups):
        try:
            _check_group(group, check_batch, deadline)
        except ConfirmationError as error:
            error.index = index
            raise
    with database.transaction(write=True, nowait=True) as session:
        if authorize:
            authorize(session)
        if review_saved(session, review.id) != review:
            raise ConfirmationError("changed")
        if monotonic() >= deadline:
            raise ConfirmationError("timeout")
        select_sequence(session, review.id)


def _check_group(group, check_batch, deadline):
    exhausted = "no_picks"
    for batch in batched(group.candidates, CHECK_BATCH):
        match = check_batch(group.saved, batch, deadline)
        if monotonic() >= deadline:
            raise ConfirmationError("timeout")
        if match is UNSUPPORTED_BATCH:
            exhausted = "unsupported"
        elif match is not None:
            if match not in batch:
                raise ConfirmationError("changed")
            return
    raise ConfirmationError(exhausted)
