"""Versioned, compact original photo choices. No derived selection or media."""

import json
import re
from dataclasses import astuple, dataclass, replace

from postcardscene import domain as d
from postcardscene.filesystem_source import _absolute_path
from postcardscene.photo_groups import MAX_GROUPS, MAX_TOTAL_PICKS, Folder, Group
from postcardscene.photo_picks import validate_picks

MAX_BYTES = 4 << 20
TOKEN = re.compile("[0-9a-f]{64}")


@dataclass(frozen=True)
class Decision:
    broad: int
    narrow: int
    choice: str
    evidence: str


@dataclass(frozen=True)
class Content:
    name: str
    seconds: str
    fit: str = "contain"
    mode: str = "ordered"
    groups: tuple[Group, ...] = ()
    decisions: tuple[Decision, ...] = ()
    baseline: tuple[int, str, str] | None = None

    def playable(self):
        if not self.groups or not self.name.strip():
            raise d.DomainError("Choose photos and enter a presentation name.")
        if (
            not self.seconds.isascii()
            or not self.seconds.isdecimal()
            or not 1 <= int(self.seconds) <= 86400
        ):
            raise d.DomainError("Enter whole seconds from 1 to 86400.")
        return dict(
            name=self.name.strip(),
            dwell=int(self.seconds),
            fit=self.fit,
            mode=self.mode,
        )

    def remove(self, index, name=None):
        """Remove one original intent and remap unaffected comparisons."""
        if not 0 <= index < len(self.groups):
            raise d.DomainError("Unknown group.")
        groups = list(self.groups)
        group = groups[index]
        if name is not None and name not in (group.picks or ()):
            raise d.DomainError("Unknown photo.")
        if name is not None and len(group.picks) > 1:
            groups[index] = replace(
                group, picks=tuple(n for n in group.picks if n != name)
            )
        else:
            groups.pop(index)

        def new_index(i):
            return i - int(i > index and len(groups) < len(self.groups))

        decisions = tuple(
            replace(item, broad=new_index(item.broad), narrow=new_index(item.narrow))
            for item in self.decisions
            if index not in (item.broad, item.narrow)
        )
        return replace(self, groups=tuple(groups), decisions=decisions)

    def add(self, group):
        for index, current in enumerate(self.groups):
            if current.folder != group.folder or bool(current.picks) != bool(
                group.picks
            ):
                continue
            if not group.picks or set(group.picks) <= set(current.picks):
                return self
            groups = list(self.groups)
            groups[index] = Group(
                group.folder, tuple(dict.fromkeys(current.picks + group.picks))
            )
            decisions = tuple(
                item
                for item in self.decisions
                if index not in (item.broad, item.narrow)
            )
            return replace(self, groups=tuple(groups), decisions=decisions)
        return replace(self, groups=self.groups + (group,))


def _identity(identity, token):
    if (
        type(identity) is not int
        or not 1 <= identity < 2**63
        or not TOKEN.fullmatch(token)
    ):
        raise d.DomainError("Invalid instance identity.")


def _scope(folder):
    if (
        folder.kind not in ("mounted_directory", "local_directory")
        or type(folder.recursive) is not bool
        or len(folder.path) > 4096
        or str(_absolute_path(folder.path)) != folder.path
    ):
        raise d.DomainError("Invalid scope.")
    d.validate_configuration(dict(path=folder.path, recursive=folder.recursive))
    if folder.source_id is not None or folder.instance is not None:
        _identity(folder.source_id, folder.instance)


class DraftLimitError(d.DomainError):
    """The proposed draft exceeds a text or storage limit."""


def _validate_text(value, error=d.DomainError):
    if type(value) is not str or len(value) > 128:
        raise error("Enter up to 128 characters.")


def _validate(content):
    _validate_text(content.name, DraftLimitError)
    _validate_text(content.seconds)
    if content.fit not in ("contain", "cover") or content.mode not in d.SEQUENCE_MODES:
        raise d.DomainError("Invalid settings.")
    if content.baseline is not None:
        identity, instance, digest = content.baseline
        _identity(identity, instance)
        if not TOKEN.fullmatch(digest):
            raise d.DomainError("Invalid baseline.")
    count = len(content.groups)
    if (
        count > MAX_GROUPS
        or sum(len(g.picks or ()) for g in content.groups) > MAX_TOTAL_PICKS
    ):
        raise d.DomainError("Choose up to 16 groups and 2048 photos.")
    seen = set()
    for group in content.groups:
        _scope(group.folder)
        key = group.folder, group.picks is None
        if key in seen or group.picks is not None and not validate_picks(group.picks):
            raise d.DomainError("Duplicate or empty group.")
        seen.add(key)
    pairs = set()
    for decision in content.decisions:
        a, b = decision.broad, decision.narrow
        pair = frozenset((a, b))
        if (
            type(a) is not int
            or type(b) is not int
            or a == b
            or not 0 <= a < count
            or not 0 <= b < count
            or pair in pairs
            or decision.choice not in ("broader", "both")
            or not TOKEN.fullmatch(decision.evidence)
        ):
            raise d.DomainError("Invalid overlap decision.")
        pairs.add(pair)


def compact(value):
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def encode(content):
    """Deduplicate scope records and store exact names only at their original group."""
    _validate(content)
    scopes = list(dict.fromkeys(group.folder for group in content.groups))
    payload = compact(
        [
            1,
            content.seconds,
            content.fit,
            content.mode,
            [astuple(folder) for folder in scopes],
            [(scopes.index(g.folder), g.picks) for g in content.groups],
            [astuple(decision) for decision in content.decisions],
            content.baseline,
        ]
    )
    if len(payload) + len(compact(content.name)) > MAX_BYTES:
        raise DraftLimitError("Draft too large.")
    return payload


def decode(name, payload):
    _validate_text(name)
    if len(payload) + len(compact(name)) > MAX_BYTES:
        raise d.DomainError("Draft too large.")
    try:
        version, seconds, fit, mode, scopes, groups, decisions, baseline = json.loads(
            payload
        )
        if (
            type(version) is not int
            or version != 1
            or len(scopes) > MAX_GROUPS
            or len(groups) > MAX_GROUPS
            or len(decisions) > 120
        ):
            raise ValueError
        folders = [Folder(*scope) for scope in scopes]
        content = Content(
            name,
            seconds,
            fit,
            mode,
            tuple(
                Group(folders[i], None if picks is None else tuple(picks))
                for i, picks in groups
            ),
            tuple(Decision(*decision) for decision in decisions),
            None if baseline is None else tuple(baseline),
        )
        if encode(content) != payload:
            raise ValueError
        return content
    except (ValueError, TypeError, IndexError, RecursionError, OverflowError):
        raise d.DomainError("Unreadable draft. Keep it for recovery.") from None


# The longest canonical v1 header includes 128 six-byte seconds escapes.
_HEADER = re.compile(
    rb'^\[1,("(?:[^"\\\x00-\x1f]|\\.)*"),"(?:contain|cover)","(?:ordered|shuffle)",(?=\[)'
)
# A decisions list ends with ,[] or the closing quote and brackets of
# the last evidence record. A baseline ends with only one bracket.
_TARGET = re.compile(
    rb'(?:,\[\]|"\]\]),(null|\[([1-9][0-9]{0,18}),"([a-f0-9]{64})","([a-f0-9]{64})"\])\]\Z'
)


def read_target(blob, name):
    """Read a tentative v1 hint. Only Resume validates the intervening arrays."""
    _validate_text(name)
    if not 38 <= len(blob) <= MAX_BYTES - len(compact(name)):
        raise ValueError
    prefix = blob.read(32)
    header = _HEADER.match(prefix)
    if not header:
        header = _HEADER.match(prefix + blob.read(768))
    if not header:
        raise ValueError
    seconds = json.loads(header[1])
    if len(seconds) > 128 or compact(seconds) != header[1]:
        raise ValueError

    # Even a 19-digit key leaves room for the decisions terminator.
    offset = max(0, len(blob) - 160)
    blob.seek(offset)
    match = _TARGET.search(blob.read(160))
    if not match or offset + match.start(1) < header.end() + len(b"[],[],[],"):
        raise ValueError
    if match[1] == b"null":
        return None
    key = int(match[2])
    if key >= 2**63:
        raise ValueError
    return key, match[3].decode(), match[4].decode()
