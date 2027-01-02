"""Bounded representative catalog choices and fresh reviewed activation."""

from contextlib import closing
from hashlib import sha256
from time import monotonic

from sqlalchemy import select

from postcardscene import domain as d
from postcardscene import rich_scenes as rich
from postcardscene.catalog import MediaCatalogState, MediaItem
from postcardscene.guided_photos import _matches, _sign
from postcardscene.image_selection import _eligible_images
from postcardscene.photo_client import PhotoClient, photos
from postcardscene.photo_groups import approved_folder, ready
from postcardscene.saved_configuration import saved_baseline
from postcardscene.settings import select_sequence


def reserve(items, remaining):
    pixels = sum(item.display_width * item.display_height for item in items)
    if pixels > remaining or any(item.size_bytes > 32 << 20 for item in items):
        return None
    return remaining - pixels


def choices(session, source, widget):
    kind = widget["kind"]
    if kind == "video":
        query = select(MediaItem).where(
            MediaItem.source_id == source.id, MediaItem.media_type == "video"
        )
    else:
        query = _eligible_images(source.id)
        if widget["picks"] is not None:
            query = query.where(MediaItem.relative_path.in_(widget["picks"]))
    items = list(
        session.scalars(
            query.order_by(MediaItem.relative_path).limit(rich.STILLS.get(kind, 1))
        )
    )
    if kind == "portrait_image_pair" and any(
        item.orientation != "portrait" for item in items
    ):
        return items[:1]
    return items


def cell_id(cell):
    """Match the runtime representative without exposing local paths over IPC."""
    return sha256(repr(cell).encode()).hexdigest()


def plan(book, session, scene, *, mixed=False):
    remaining = 24000000
    result = []
    sources = {rich.binding(s): s for s in d.list_sources(session) if s.enabled}
    for layer in scene["layers"]:
        widget = layer["widget"]
        if not widget or widget["kind"] in (
            "text_panel",
            "web_view",
            "weather",
            "mapped_value",
            "headlines",
        ):
            result.append(None)
            continue
        source = sources.get(widget["source"])
        if source and source.kind == "immich":
            result.append(("Immich · Check availability before Show", None, []))
            continue
        if not source or not ready(session.get(MediaCatalogState, source.id)):
            result.append(("missing or catalog pending", None, []))
            continue
        folder = approved_folder(session, source.id, book.policy)
        items = choices(session, source, widget)
        cells = []
        reason = "empty or missing picks" if not items else ""
        groups = [[i] for i in items] if widget["kind"] == "photo_strip" else [items]
        for group in groups:
            if not mixed and widget["kind"] != "video":
                budget = reserve(group, remaining)
                if budget is None:
                    reason = "32 MiB file or 24 MP Scene limit"
                    continue
                remaining = budget
            cells.extend(
                (
                    i.relative_path,
                    i.size_bytes,
                    i.mtime_ns,
                    i.display_width,
                    i.display_height,
                )
                for i in group
            )
        result.append((reason, folder, cells))
    return result


def probe(scene, planned, deadline, *, client=None):
    activation = client is not None
    results = []
    for i, entry in enumerate(planned):
        samples = []
        if entry is None:
            results.append(dict(samples=[], reason=""))
            continue
        reason, folder, cells = entry
        kind = scene["layers"][i]["widget"]["kind"]
        for name, size, mtime, width, height in cells:
            if kind == "video" and not activation:
                reason = "Video placeholder · Play sample on request"
                continue
            reply = photos(
                "rich_check" if activation else "rich",
                folder.path,
                folder.recursive,
                [(name, size, mtime)],
                kind=folder.kind,
                deadline=deadline,
                client=client,
            )
            if (
                reply.get("video")
                if kind == "video"
                else reply.get("verified" if activation else "photo")
                and (reply.get("width"), reply.get("height")) == (width, height)
            ):
                samples.append(reply)
            else:
                reason = "sample failed or file changed"
                if activation and kind == "photo_strip" and "error" in reply:
                    # The listener ends this connection on terminal errors.
                    # Reconnect lazily for the next cell under the same deadline.
                    client.close()
        if kind == "portrait_image_pair" and len(samples) != len(cells):
            samples = []
        if activation and not samples:
            raise ValueError(
                f"Layer {i + 1} · {reason}. Check Source, refresh catalog and review again."
            )
        results.append(dict(samples=samples, reason=reason))
    return results


def activation(book, session, key, *, mixed=False):
    book.owner(session)
    show = d.get_sequence(session, key)
    members = d.list_sequence_memberships(session, key)
    if (
        not show.enabled
        or not 1 <= len(members) <= 16
        or show.mode not in ("ordered", "shuffle")
    ):
        raise ValueError("Enable the inactive show and check its order first.")
    plans = []
    for i, m in enumerate(members):
        row = d.get_scene(session, m.scene_id)
        if row.execution != "rich" or not row.enabled or m.position != i:
            raise ValueError("Use a rich copy and review every Scene.")
        scene, ids = rich.read_scene(session, row)
        scene["override"] = m.duration_override_seconds
        rich.validate_scene(scene)
        rich.resolve_sources(session, [scene])
        if not all(d.get_widget(session, key).enabled for key in ids):
            raise ValueError("Replace disabled Widgets first.")
        plans.append((scene, plan(book, session, scene, mixed=mixed)))
    # Consent binds configuration. Only the short activation operation pins
    # representative files, so catalog recovery can happen after review.
    return _sign(book, "rich-show", saved_baseline(session, key, full=True)), plans


def activate(book, key, supplied):
    end = monotonic() + 5
    with book.database.transaction() as session:
        proof, plans = activation(book, session, key)
    if not _matches(proof, supplied):
        raise ValueError("Show or selection changed. Review again.")
    with closing(PhotoClient()) as client:
        for scene, planned in plans:
            probe(scene, planned, end, client=client)
    with book.database.transaction(write=True, nowait=True) as session:
        if activation(book, session, key) != (proof, plans) or monotonic() >= end:
            raise ValueError("Review changed or timed out. Check Sources and retry.")
        select_sequence(session, key, reviewed_rich=True)
