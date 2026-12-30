"""Durable Widget intent and transient, scoped Immich observations."""

import re
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from unicodedata import category
from uuid import UUID


def identity(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("identity")
    return value


def component(value):
    if (
        not isinstance(value, str)
        or value in ("", ".", "..")
        or len(value.encode()) > 255
        or any(c in "/\\" or category(c) in {"Cc", "Cs"} for c in value)
    ):
        raise ValueError("directory")
    return value


def source_path(path):
    if not isinstance(path, str) or len(path.encode()) > 4096:
        raise ValueError("path")
    parts = path.removeprefix("/").split("/")
    return path.startswith("/"), tuple(component(p) for p in parts)


def timestamp(value):
    if isinstance(value, str) and len(value) <= 64:
        try:
            when = datetime.fromisoformat(value)
            if when.tzinfo:
                return when
        except ValueError:
            pass
    return None


@dataclass(frozen=True)
class Asset:
    id: str
    owner: str
    kind: str
    width: int
    height: int
    updated: datetime
    edited: bool | None
    captured: datetime | None
    path: tuple | None
    visible: bool

    @property
    def directory(self):
        if self.path:
            library, absolute, parts = self.path
            return library, absolute, parts[:-1]
        return None

    @classmethod
    def read(cls, row):
        flags = [row[k] for k in ("isArchived", "isTrashed", "isOffline")]
        visibility = row["visibility"]
        edited = row.get("isEdited")
        updated = timestamp(row["updatedAt"])
        if (
            not all(type(v) is bool for v in flags)
            or visibility not in ("timeline", "archive", "hidden", "locked")
            or (edited is not None and type(edited) is not bool)
            or not updated
            or not isinstance(row["type"], str)
        ):
            raise ValueError("metadata")
        width, height = row["width"], row["height"]
        valid_size = all(type(n) is int and 0 < n < 2**31 for n in (width, height))
        try:
            library = row["libraryId"]
            if library is not None:
                identity(library)
            path = (library, *source_path(row["originalPath"]))
        except (ValueError, KeyError):
            path = None
        return cls(
            identity(row["id"]),
            identity(row["ownerId"]),
            row["type"],
            width if valid_size else 0,
            height if valid_size else 0,
            updated,
            edited,
            timestamp(row.get("fileCreatedAt")),
            path,
            visibility == "timeline" and not any(flags),
        )


def fields(data, *names):
    if not isinstance(data, dict) or data.keys() != set(names):
        raise ValueError("fields")


def labelled_fields(data, *names):
    """A private selection caption is never part of membership or authorization."""
    if isinstance(data, dict) and "label" in data:
        label = data["label"]
        if (
            not isinstance(label, str)
            or not 1 <= len(label) <= 255
            or not label.isprintable()
        ):
            raise ValueError("label")
        names = (*names, "label")
    fields(data, *names)


@dataclass(frozen=True)
class Selection:
    instance: str
    kind: str
    mode: str
    album: str | None = None
    picks: tuple = ()
    scope: tuple | None = None
    recursive: bool = False
    names: tuple = ()

    @classmethod
    def read(cls, data):
        fields(data, "version", "instance", "kind", "mode", "values")
        instance, kind, mode, v = (
            data[k] for k in ("instance", "kind", "mode", "values")
        )
        if (
            type(data["version"]) is not int
            or data["version"] != 1
            or not isinstance(instance, str)
            or not re.fullmatch("[0-9a-f]{64}", instance)
            or kind not in ("IMAGE", "VIDEO")
        ):
            raise ValueError("selection")
        if mode == "album":
            labelled_fields(v, "album")
            return cls(instance, kind, mode, album=identity(v["album"]))
        if mode == "individual":
            fields(v, "picks")
            if not isinstance(v["picks"], list) or not 1 <= len(v["picks"]) <= 768:
                raise ValueError("picks")
            picks = {}
            for pick in v["picks"]:
                labelled_fields(pick, "asset", "album")
                album = pick["album"]
                picks.setdefault(
                    identity(pick["asset"]), None if album is None else identity(album)
                )
            return cls(instance, kind, mode, picks=tuple(picks.items()))
        if mode not in ("folder", "named"):
            raise ValueError("mode")
        return cls.folder(instance, kind, mode, v)

    @classmethod
    def folder(cls, instance, kind, mode, v):
        fields(
            v,
            "library",
            "absolute",
            "prefix",
            "names" if mode == "named" else "recursive",
        )
        library = v["library"]
        if library is not None:
            identity(library)
        recursive = v.get("recursive", True)
        if (
            type(v["absolute"]) is not bool
            or type(recursive) is not bool
            or not isinstance(v["prefix"], list)
        ):
            raise ValueError("scope")
        prefix = tuple(map(component, v["prefix"]))
        if len("/".join(prefix).encode()) + int(v["absolute"]) > 4096:
            raise ValueError("scope")
        names = ()
        if mode == "named":
            if not isinstance(v["names"], list):
                raise ValueError("names")
            names = tuple(dict.fromkeys(map(component, v["names"])))
            if not 1 <= len(names) <= 16:
                raise ValueError("names")
        return cls(
            instance,
            kind,
            mode,
            scope=(library, v["absolute"], prefix),
            recursive=recursive,
            names=names,
        )

    @property
    def query_id(self):
        """Identify normalized intent across private worker IPC without sending paths."""
        return sha256(repr(self).encode()).hexdigest()

    def matches(self, asset, account, album=None):
        """The caller supplies the actual membership query scope."""
        if not asset.visible or not asset.width or asset.kind != self.kind:
            return False
        if album is None and asset.owner != account:
            return False
        if self.mode == "individual":
            return (asset.id, album) in self.picks
        if self.mode == "album":
            return self.album == album
        if (
            album is not None
            or not asset.directory
            or asset.directory[:2] != self.scope[:2]
        ):
            return False
        path, prefix = asset.directory[2], self.scope[2]
        if path[: len(prefix)] != prefix:
            return False
        suffix = path[len(prefix) :]
        if self.names:
            return any(name in self.names for name in suffix)
        return self.recursive or not suffix


def widget_selection(config, kind, instance):
    """Fail closed on unknown versions or a mismatched Widget or Source."""
    try:
        selection = Selection.read(config["immich"])
        if (
            selection.instance != instance
            or kind not in ("image", "portrait_image_pair", "photo_strip", "video")
            or selection.kind != ("VIDEO" if kind == "video" else "IMAGE")
        ):
            raise ValueError
        return selection
    except (ValueError, TypeError, KeyError):
        raise ValueError("Check the Immich Source and media selection.") from None


def validate_binding(source, fields):
    from postcardscene.domain import DomainError

    config = fields["configuration"]
    if source and source.kind == "immich":
        try:
            widget_selection(config, fields["kind"], source.instance)
        except ValueError as error:
            raise DomainError(str(error)) from None
    elif "immich" in config:
        raise DomainError("Select an Immich Source.")
