"""Review and normalize choices from existing approved filesystem Sources."""

from dataclasses import dataclass, replace
from itertools import chain
from pathlib import Path

from sqlalchemy import select

from postcardscene import domain as d
from postcardscene.catalog import MediaCatalogState, MediaItem
from postcardscene.filesystem_source import _absolute_path
from postcardscene.image_selection import _eligible_images
from postcardscene.photo_picks import validate_picks

MAX_GROUPS = 16
MAX_TOTAL_PICKS = 2048


@dataclass(frozen=True)
class Folder:
    source_id: int | None
    kind: str
    path: str
    recursive: bool
    instance: str | None


@dataclass(frozen=True)
class Group:
    folder: Folder
    picks: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Selection:
    """Show covered names before accepting the normalized groups."""

    submitted: tuple[Group, ...]
    groups: tuple[Group, ...]
    covered: tuple[Group, ...]


def mounted_conflicts(session, groups):
    """Declared network locations remain reserved even when disabled or offline."""
    local = {
        i: (Path(g.folder.path), g.folder.recursive and g.picks is None)
        for i, g in enumerate(groups)
        if g.folder.kind == "local_directory"
    }
    if not local:
        return set()
    declared = select(d.Source.configuration["path"].as_string()).where(
        d.Source.kind == "mounted_directory"
    )
    pending = (g.folder.path for g in groups if g.folder.kind == "mounted_directory")
    conflicts = set()
    for path in chain(pending, session.scalars(declared)):
        try:
            mount = _absolute_path(path)
        except ValueError:
            continue
        for index, (folder, recursive) in local.items():
            if (
                folder.is_relative_to(mount)
                or recursive
                and mount.is_relative_to(folder)
            ):
                conflicts.add(index)
    return conflicts


def approved_folder(session, source_id, policy):
    """Bind an approved Source to current host roots without probing storage."""
    source = d.get_source(session, source_id)
    config = source.configuration
    if (
        not source.enabled
        or source.kind not in ("local_directory", "mounted_directory")
        or type(config) is not dict
        or set(config) != {"path", "recursive"}
        or type(config["recursive"]) is not bool
    ):
        raise d.DomainError("Choose an enabled filesystem Source.")
    path = _absolute_path(config["path"])
    if str(path) != config["path"] or not any(
        path.is_relative_to(root) for root in policy.allowed_roots
    ):
        raise d.DomainError("Choose an approved folder.")
    return Folder(
        source.id, source.kind, str(path), config["recursive"], source.instance
    )


def ready(state):
    return (
        state
        and not state.refresh_pending
        and not state.interrupted
        and state.last_result == "ready"
    )


def _merge(groups):
    if (
        type(groups) not in (tuple, list)
        or not 1 <= len(groups) <= MAX_TOTAL_PICKS + MAX_GROUPS
    ):
        raise d.DomainError("Supply a bounded, nonempty photo selection.")
    merged = {}
    total = 0
    for group in groups:
        key = group.folder, group.picks is None
        names = merged.setdefault(key, set())
        if len(merged) > MAX_GROUPS:
            raise d.DomainError(
                f"Choose up to {MAX_GROUPS} groups before consolidation."
            )
        if group.picks is not None:
            if type(group.picks) is not tuple or not group.picks:
                raise d.DomainError("Choose at least one photo in each exact group.")
            total += len(group.picks)
            if total > MAX_TOTAL_PICKS:
                raise d.DomainError(f"Submit up to {MAX_TOTAL_PICKS} photo names.")
            if any(type(name) is not str for name in group.picks):
                raise d.DomainError("Choose direct photo names.")
            names.update(group.picks)
    return tuple(
        Group(folder, None if whole else validate_picks(tuple(names)))
        for (folder, whole), names in merged.items()
    )


def review_groups(session, groups, policy):
    """Collapse only catalog-proven overlap in the same pinned Source scope."""
    submitted = _merge(groups)
    folders = {group.folder for group in submitted}
    for folder in folders:
        if approved_folder(session, folder.source_id, policy) != folder:
            raise d.DomainError("Folder changed. Review the selection again.")
    whole = {group.folder for group in submitted if group.picks is None}
    result = []
    covered = []
    for group in submitted:
        source_id = group.folder.source_id
        if (
            group.picks
            and group.folder in whole
            and ready(session.get(MediaCatalogState, source_id))
        ):
            query = _eligible_images(source_id).where(
                MediaItem.relative_path.in_(group.picks)
            )
            known = set(
                session.scalars(query.with_only_columns(MediaItem.relative_path))
            )
            if known:
                covered.append(replace(group, picks=tuple(sorted(known))))
                remaining = tuple(name for name in group.picks if name not in known)
                if not remaining:
                    group = Group(group.folder)
                else:
                    group = replace(group, picks=remaining)
        if group not in result:
            result.append(group)
    return Selection(submitted, tuple(result), tuple(covered))
