"""Rich draft ownership, copy/adoption and reviewed conversion."""

import hashlib
import json
from time import time_ns

from sqlalchemy import func, select

from postcardscene import domain as d
from postcardscene import rich_scenes as rich
from postcardscene.catalog import MediaCatalogState
from postcardscene.catalog_requests import queue_catalog_refresh
from postcardscene.draft_store import PhotoDraft, new_token
from postcardscene.guided_photos import _matches, _sign
from postcardscene.photo_groups import MAX_TOTAL_PICKS, approved_folder, ready
from postcardscene.photo_picks import pick_bytes
from postcardscene.saved_configuration import (
    _record_dependencies,
    saved_baseline,
    selection_identity,
)

LIMIT = 4 * 1024 * 1024


def empty(box=rich.FULL):
    return dict(box=box, widget=None, fit="contain", opacity=100)


def blank():
    return dict(
        name="Scene 1",
        layout="single",
        seconds=None,
        override=None,
        transition="cut",
        layers=[empty()],
    )


def copy_scene(session, row):
    if row.execution == "rich":
        scene, ids = rich.read_scene(session, row)
        for layer, key in zip(scene["layers"], ids, strict=True):
            if not d.get_widget(session, key).enabled:
                layer.update(empty(layer["box"]))
        return scene
    placements = d.list_scene_placements(session, row.id)
    if row.execution != "legacy" or tuple(
        p.region for p in placements
    ) != d.SCENE_LAYOUTS.get(row.layout):
        raise ValueError("Repair this Scene in Advanced first.")
    layers = []
    video_seen = False
    for box, p in zip(rich.PRESETS[row.layout], placements, strict=True):
        widget = d.get_widget(session, p.widget_id)
        layer = empty(box)
        if widget.enabled and not (
            widget.kind == "web_view" and row.layout != "single"
        ):
            spec = rich.copy_widget(session, widget)
            layer.update(
                widget=spec,
                fit=None
                if widget.kind == "web_view"
                else spec["configuration"].get("fit", "contain"),
            )
            try:
                rich.validate_layer(layer, True)
                if widget.kind == "video":
                    if video_seen:
                        raise ValueError("Only one video is supported.")
                    video_seen = True
            except ValueError:
                layer = empty(box)
        layers.append(layer)
    return dict(
        name=row.name,
        layout=row.layout,
        transition="cut",
        seconds=row.duration_seconds,
        override=None,
        layers=layers,
    )


def baseline(session, original):
    if original is None:
        return None
    kind, key = original
    if kind == "sequence":
        return list(saved_baseline(session, key, full=True))

    digest = hashlib.sha256()
    d.get_scene(session, key)
    _record_dependencies(session, digest, [key])
    return rich.digest([digest.hexdigest(), selection_identity(session)])


def create(book, kind, key, *, instance=None, guided=False):
    with book.writer() as (session, owner, _):
        if kind is not None:
            if kind not in ("sequence", "scene") or not rich.number(key, 1, 2**63 - 1):
                raise ValueError("Choose a saved show or Scene.")
            original_row = (
                d.get_sequence(session, key)
                if kind == "sequence"
                else d.get_scene(session, key)
            )
            if instance != original_row.instance:
                raise ValueError("Original changed. Choose it again.")
        original = None
        name = "New show"
        mode = "ordered"
        rows = []
        if kind == "sequence":
            original = [kind, key]
            show = d.get_sequence(session, key)
            name, mode = show.name[:120] + " copy", show.mode
            rows = [
                (d.get_scene(session, m.scene_id), m.duration_override_seconds)
                for m in d.list_sequence_memberships(session, key)
            ]
        elif kind == "scene":
            original = [kind, key]
            rows = [(d.get_scene(session, key), None)]
        if len(rows) > 16:
            raise ValueError(
                f"{len(rows)} Scenes exceed the 16 occurrence limit. Shorten the show in Advanced."
            )
        scenes = []
        pending = {}
        for i, (row, seconds) in enumerate(rows):
            scene = copy_scene(session, row)
            scene["override"] = seconds
            if row.execution == "legacy" and row.layout != "single":
                pending[str(i)] = "Previously skipped"
            if not row.enabled:
                pending[str(i)] = (
                    "Previously skipped · " if str(i) in pending else ""
                ) + "Disabled Scene · remove and add a replacement"
            scenes.append(dict(key=str(i), scene=scene))
        if not scenes:
            scenes = [dict(key="0", scene=blank())]
            if guided:
                scenes[0]["scene"]["layers"][0]["widget"] = dict(
                    kind="image",
                    name="Photos",
                    source=None,
                    configuration={},
                    picks=None,
                )
        data = dict(
            version=1,
            original=original,
            baseline=baseline(session, original),
            pending=pending,
            show=dict(name=name, mode=mode, scenes=scenes),
        )
        row = PhotoDraft(id=new_token(), owner=owner, kind="rich")
        store(row, data)
        session.add(row)
        return row.id


def validate(show, complete=False):
    rich.fields(show, "name mode scenes")
    if (
        type(show["name"]) is not str
        or len(show["name"]) > 128
        or show["mode"] not in ("ordered", "shuffle")
    ):
        raise ValueError("Choose an order and use up to 128 characters for the name.")
    if complete:
        d._validate_name_enabled(show["name"], True)
    items = show["scenes"]
    if type(items) is not list or not 1 <= len(items) <= 16:
        raise ValueError("Use 1–16 Scenes.")
    keys = set()
    sources = set()
    count = 0
    path_bytes = 0
    for item in items:
        rich.fields(item, "key scene")
        key = item["key"]
        if not isinstance(key, str) or not 1 <= len(key) <= 64 or key in keys:
            raise ValueError("Invalid occurrence.")
        keys.add(key)
        try:
            rich.validate_scene(item["scene"], complete=complete)
        except ValueError as error:
            raise ValueError(f"Scene {len(keys)} · {error}") from None
        for layer in item["scene"]["layers"]:
            widget = layer["widget"]
            if widget and widget["source"]:
                sources.add(widget["source"])
                if (
                    widget
                    and widget["kind"] == "headlines"
                    and (second := widget["configuration"]["second"])
                ):
                    sources.add(second)
                remote = widget["configuration"].get("immich")
                if remote and remote["mode"] == "individual":
                    count += len(remote["values"]["picks"])
            if widget and widget["picks"]:
                count += len(widget["picks"])
                path_bytes += pick_bytes(widget["picks"])
    if path_bytes > 512 * 1024:
        raise ValueError(
            "Choose fewer photos or shorter paths. Each presentation allows 512 KiB "
            "of photo paths, including repeated Scenes."
        )
    if len(sources) > 16 or count > MAX_TOTAL_PICKS:
        raise ValueError(
            f"{len(sources)} Sources and {count} picks. Limits are 16 and {MAX_TOTAL_PICKS}."
        )


def store(row, data):
    validate(data["show"])
    payload = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()
    if len(payload) > LIMIT:
        raise ValueError("Reduce the draft to 4 MiB.")
    row.payload = payload
    row.name = data["show"]["name"]
    row.revision = new_token()
    row.modified_ns = time_ns()


def read(book, session, key, revision=None):
    row = session.scalar(
        select(PhotoDraft).where(
            PhotoDraft.owner == book.owner(session),
            PhotoDraft.kind == "rich",
            PhotoDraft.id == key,
            func.length(PhotoDraft.payload) <= LIMIT,
            func.typeof(PhotoDraft.payload) == "blob",
        )
    )
    if not row or revision is not None and row.revision != revision:
        raise ValueError("Draft changed or missing. Reopen from Presentations.")
    data = json.loads(row.payload)
    rich.fields(data, "version original baseline pending show")
    if not rich.number(data["version"], 1, 1):
        raise ValueError("Unsupported rich draft version.")
    validate(data["show"])
    return row, data


def update(row, data, show, decisions):
    validate(show)
    pending = data["pending"]
    if type(decisions) is not dict or decisions.keys() - pending.keys():
        raise ValueError("Review each previously skipped Scene.")
    current = {item["key"]: item["scene"] for item in show["scenes"]}
    prior = {item["key"]: item["scene"] for item in data["show"]["scenes"]}
    for key, reason in list(pending.items()):
        action = decisions.get(key)
        if (
            action == "remove"
            and key not in current
            or action == "include"
            and key in current
            and reason == "Previously skipped"
        ):
            del pending[key]
        elif action or current.get(key) != prior[key]:
            raise ValueError(
                "Include or remove each skipped occurrence before changing it."
            )
    data["show"] = show
    store(row, data)


def review(book, session, row, data):
    if data["pending"]:
        raise ValueError("Resolve each skipped or disabled occurrence.")
    if data["baseline"] != baseline(session, data["original"]):
        raise ValueError("Original or selection changed. Start a fresh copy.")
    show = data["show"]
    validate(show, True)
    scenes = [i["scene"] for i in show["scenes"]]
    sources = rich.resolve_sources(session, scenes)
    refresh = set()
    for scene in scenes:
        for layer in scene["layers"]:
            source = sources.get(layer["widget"]["source"])
            if source and source.kind not in (
                "web_url",
                "weather",
                "immich",
                "feed",
                "mapped_json",
            ):
                if len(approved_folder(session, source.id, book.policy).path) > 4096:
                    raise ValueError("Choose a Source path of up to 4096 characters.")
                if not ready(session.get(MediaCatalogState, source.id)):
                    refresh.add(source.id)
    proof = _sign(
        book,
        "rich-save",
        row.id,
        row.revision,
        selection_identity(session),
        sorted(refresh),
    )
    return proof, refresh, sources


def save(book, session, row, data, supplied):
    proof, refresh, sources = review(book, session, row, data)
    if not _matches(proof, supplied):
        raise ValueError("Review this draft again.")
    show = data["show"]
    members = []
    for item in show["scenes"]:
        scene = item["scene"]
        members.append((rich.insert_scene(session, scene, sources), scene["override"]))
    sequence = d.create_sequence(
        session, name=show["name"], mode=show["mode"], memberships=members
    )
    for identity in refresh:
        queue_catalog_refresh(session, identity)
    session.delete(row)
    return sequence.id
