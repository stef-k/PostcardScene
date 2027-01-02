"""One strict Scene format for editing, conversion and playback reads."""

import hashlib
import json
import unicodedata

from postcardscene import domain as d
from postcardscene.connections.records import SecondFeed
from postcardscene.image_selection import validate_image_configuration
from postcardscene.photo_picks import validate_picks
from postcardscene.video_selection import validate_video_configuration
from postcardscene.web_selection import validate_web_configuration, validate_web_source

FULL = [0, 0, 10000, 10000]
PRESETS = {
    "single": [FULL],
    "split_vertical": [[0, 0, 5000, 10000], [5000, 0, 5000, 10000]],
    "split_horizontal": [[0, 0, 10000, 5000], [0, 5000, 10000, 5000]],
    "panel": [FULL, [500, 6500, 9000, 3000]],
    "strip": [[0, 0, 10000, 7500], [0, 7500, 10000, 2500]],
}
STILLS = {"image": 1, "portrait_image_pair": 2, "photo_strip": 3}
WEB_HELP = (
    "Web pages need their own full-screen Scene. Add this page as a separate Scene."
)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def binding(source):
    if source.kind in ("weather", "immich", "feed", "mapped_json"):
        from sqlalchemy.orm import object_session

        from postcardscene.connections.records import Binding

        record = object_session(source).get(Binding, source.id)
        return source.instance + (record.revision if record else "0" * 32)
    return digest([source.instance, source.kind, source.configuration])


def weather_options(config):
    fields(config, "units place icon today humidity")
    if config["units"] not in ("C", "F") or any(
        type(config[k]) is not bool for k in ("place", "icon", "today", "humidity")
    ):
        raise ValueError("Check Weather units and fields.")


def fields(value, keys):
    if type(value) is not dict or set(value) != set(keys.split()):
        raise ValueError("Unexpected or missing fields. Reload the draft.")


def number(n, low, high):
    return type(n) is int and low <= n <= high


def validate_box(box):
    if (
        type(box) is not list
        or len(box) != 4
        or not all(number(n, 0, 10000) for n in box)
    ):
        raise ValueError("Enter percentages with up to two decimals.")
    x, y, w, h = box
    if min(w, h) < 1000 or x + w > 10000 or y + h > 10000:
        raise ValueError(
            "Keep the box inside the viewport with at least 10% width and height."
        )


def covered(box, above):
    """Sample each rectangular subdivision induced by opaque edges."""
    x, y, w, h = box
    xs = {x}
    ys = {y}
    for a, b, c, e in above:
        xs.update([a, a + c])
        ys.update([b, b + e])
    return all(
        any(a <= i < a + c and b <= j < b + e for a, b, c, e in above)
        for i in xs
        if x <= i < x + w
        for j in ys
        if y <= j < y + h
    )


def literal(body):
    if not isinstance(body, str):
        raise ValueError("Enter text.")
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not 1 <= len(body) <= 512 or any(
        c != "\n" and unicodedata.category(c) in ("Cc", "Cs") for c in body
    ):
        raise ValueError("Use 1–512 characters without controls.")
    return body


def validate_layer(layer, complete):
    fields(layer, "box opacity fit widget")
    validate_box(layer["box"])
    widget = layer["widget"]
    if widget is None:
        if complete:
            raise ValueError("Fill or remove empty layers.")
        kind = None
    else:
        fields(widget, "name kind source configuration picks")
        kind = widget["kind"]
        d._validate_name_enabled(widget["name"], True)
        validate_content(widget, complete)
    low = 80 if kind in ("text_panel", "weather", "mapped_value", "headlines") else 10
    if not number(layer["opacity"], low, 100):
        raise ValueError(f"Opacity must be {low}–100%.")
    if kind in ("web_view", "text_panel", "weather", "mapped_value", "headlines"):
        if layer["fit"] is not None:
            raise ValueError("Fit applies only to photos and video.")
    elif layer["fit"] not in ("contain", "cover"):
        raise ValueError("Choose Contain or Cover.")
    return kind


def validate_content(widget, complete):
    kind = widget["kind"]
    config = widget["configuration"]
    source = widget["source"]
    if not isinstance(kind, str) or kind not in d.WIDGET_KINDS:
        raise ValueError("Choose a supported Widget.")
    if kind == "text_panel":
        fields(config, "body")
        if source is not None:
            raise ValueError("Text cannot have a Source.")
        if (
            not complete
            and isinstance(config["body"], str)
            and not config["body"].strip()
        ):
            config["body"] = ""
        else:
            config["body"] = literal(config["body"])
    else:
        remote = isinstance(config, dict) and "immich" in config
        if (source is not None or complete) and (
            type(source) is not str
            or len(source)
            != (
                96 if kind in ("weather", "headlines", "mapped_value") or remote else 64
            )
            or any(c not in "0123456789abcdef" for c in source)
        ):
            raise ValueError("Choose a saved Source.")
        if remote:
            from postcardscene.immich.selection import widget_selection

            if not source or widget["picks"] is not None:
                raise ValueError("Choose Immich media from one Source.")
            if complete or config["immich"] is not None:
                widget_selection(config, kind, source[:64])
                d.validate_configuration(config)
            config = {k: v for k, v in config.items() if k != "immich"}
        if kind == "headlines":
            fields(config, "second")
            second = config["second"]
            if second is not None and (
                not isinstance(second, str)
                or len(second) != 96
                or any(c not in "0123456789abcdef" for c in second)
                or second[:64] == (source or "")[:64]
            ):
                raise ValueError("Choose two distinct feeds.")
        elif kind == "mapped_value":
            fields(config, "mapping")
            if (complete or config["mapping"] is not None) and (
                not isinstance(config["mapping"], str) or len(config["mapping"]) != 32
            ):
                raise ValueError("Choose a mapped field.")
        elif kind == "weather":
            weather_options(config)
        elif kind in STILLS:
            validate_image_configuration(kind, config)
        elif kind == "video":
            validate_video_configuration(kind, config)
        else:
            validate_web_configuration(kind, config)
    if widget["picks"] is not None:
        if kind not in STILLS or not validate_picks(widget["picks"], recursive=True):
            raise ValueError("Choose photos or explicitly use the entire folder.")


def validate_scene(scene, *, complete=True):
    fields(scene, "name layout transition seconds override layers")
    d._validate_name_enabled(scene["name"], True)
    if any(
        n is not None and not number(n, 1, 86400)
        for n in (scene["seconds"], scene["override"])
    ):
        raise ValueError("Use 1–86400 seconds or leave blank.")
    if scene["transition"] not in ("cut", "fade"):
        raise ValueError("Choose Cut or Fade.")
    layers = scene["layers"]
    if type(layers) is not list or not 1 <= len(layers) <= 4:
        raise ValueError("Use one to four layers.")
    kinds = [validate_layer(layer, complete) for layer in layers]
    layout = scene["layout"]
    if layout != "custom" and (
        layout not in tuple(d.SCENE_LAYOUTS)
        or [layer["box"] for layer in layers] != PRESETS[layout]
    ):
        raise ValueError("Use custom layout for changed geometry.")
    if "web_view" in kinds and (
        layout != "single"
        or scene["transition"] != "cut"
        or layers[0]["opacity"] != 100
    ):
        raise ValueError(WEB_HELP)
    if kinds.count("video") > 1 or sum(STILLS.get(k, 0) for k in kinds) > 4:
        raise ValueError(
            "Allow one video and four photos total. Pairs use two and strips use three."
        )
    if complete and "video" in kinds:
        index = kinds.index("video")
        above = [
            layer["box"]
            for layer in layers[index + 1 :]
            if layer["opacity"] == 100 and layer["widget"]
        ]
        if covered(layers[index]["box"], above):
            raise ValueError("Uncover the video or reduce the opacity above it.")


def region(layout, position):
    return (
        f"layer_{position}" if layout == "custom" else d.SCENE_LAYOUTS[layout][position]
    )


def copy_widget(session, widget):
    source = session.get(d.Source, widget.source_id) if widget.source_id else None
    config = widget.configuration.copy()
    if widget.kind == "headlines":
        link = session.get(SecondFeed, widget.id)
        config["second"] = (
            binding(d.get_source(session, link.source_id)) if link else None
        )
    picks = d.photo_picks(session, widget)
    return dict(
        name=widget.name,
        kind=widget.kind,
        configuration=config,
        source=binding(source) if source else None,
        picks=list(picks) if picks is not None else None,
    )


def read_scene(session, row):
    layers = []
    ids = []
    for i, p in enumerate(d.list_scene_placements(session, row.id)):
        if (
            i >= 4
            or i != p.position
            or p.widget_id in ids
            or row.layout not in (*d.SCENE_LAYOUTS, "custom")
        ):
            raise ValueError("Invalid placement.")
        if (
            row.layout != "custom"
            and i >= len(d.SCENE_LAYOUTS[row.layout])
            or p.region != region(row.layout, i)
        ):
            raise ValueError("Invalid region.")
        widget = d.get_widget(session, p.widget_id)
        ids.append(widget.id)
        layers.append(
            dict(
                box=[p.x, p.y, p.width, p.height],
                opacity=p.opacity,
                fit=p.fit,
                widget=copy_widget(session, widget),
            )
        )
    scene = dict(
        name=row.name,
        layout=row.layout,
        transition=row.transition,
        seconds=row.duration_seconds,
        override=None,
        layers=layers,
    )
    validate_scene(scene)
    return scene, tuple(ids)


def resolve_sources(session, scenes):
    sources = {binding(s): s for s in d.list_sources(session) if s.enabled}
    for scene in scenes:
        for layer in scene["layers"]:
            widget = layer["widget"]
            if widget["kind"] == "text_panel":
                continue
            source = sources.get(widget["source"])
            if not source or (widget["kind"] == "web_view") != (
                source.kind == "web_url"
            ):
                raise ValueError(
                    "Source changed or unavailable. Choose an enabled compatible Source again."
                )
            if source.kind == "immich" and "immich" in widget["configuration"]:
                continue
            if widget["kind"] in ("headlines", "mapped_value"):
                from postcardscene.connections.records import data_source

                config = widget["configuration"]
                try:
                    if widget["kind"] == "headlines":
                        data_source(session, source, "feed")
                        if config["second"]:
                            data_source(session, sources.get(config["second"]), "feed")
                    else:
                        data_source(session, source, "mapped_json", config["mapping"])
                except ValueError:
                    raise ValueError(
                        "Choose enabled, reviewed feeds or a current mapped field."
                    ) from None
            elif widget["kind"] == "weather":
                from postcardscene.connections.records import weather_source

                try:
                    weather_source(session, source)
                except ValueError:
                    raise ValueError(
                        "Choose an enabled, reviewed Weather Source."
                    ) from None
            elif source.kind not in d.SOURCE_KINDS:
                raise ValueError("Choose a compatible Source.")
            elif source.kind == "web_url":
                validate_web_source(source.kind, source.configuration)
            elif widget["picks"] and source.configuration.get("recursive") is not True:
                validate_picks(widget["picks"])
    return sources


def insert_scene(session, scene, sources):
    validate_scene(scene)
    row = d.Scene(
        id=d._next_composition_id(
            session,
            d.Scene.id,
            d.SequenceMembership.scene_id,
            d.ScenePlacement.scene_id,
        ),
        name=scene["name"].strip(),
        layout=scene["layout"],
        duration_seconds=scene["seconds"],
        enabled=True,
        execution="rich",
        transition=scene["transition"],
    )
    session.add(row)
    session.flush()
    for i, layer in enumerate(scene["layers"]):
        spec = layer["widget"]
        source = sources[spec["source"]] if spec["source"] else None
        widget = d.create_widget(
            session,
            name=spec["name"],
            kind=spec["kind"],
            source_id=source.id if source else None,
            configuration={} if spec["kind"] == "headlines" else spec["configuration"],
        )
        if spec["kind"] == "headlines" and (second := spec["configuration"]["second"]):
            session.add(SecondFeed(widget_id=widget.id, source_id=sources[second].id))
        if spec["picks"] is not None:
            d.set_photo_picks(session, widget.id, spec["picks"], recursive=True)
        x, y, w, h = layer["box"]
        session.add(
            d.ScenePlacement(
                scene_id=row.id,
                widget_id=widget.id,
                position=i,
                region=region(row.layout, i),
                x=x,
                y=y,
                width=w,
                height=h,
                opacity=layer["opacity"],
                fit=layer["fit"],
            )
        )
    session.flush()
    return row.id
