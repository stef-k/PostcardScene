"""One bounded set of catalog and live observations for original choices."""

from contextlib import closing
from dataclasses import dataclass, field, replace
from hashlib import sha256
from itertools import batched, combinations
from pathlib import Path

from postcardscene.catalog import MediaCatalogState, MediaItem
from postcardscene.image_selection import _eligible_images
from postcardscene.photo_client import PhotoClient, photos
from postcardscene.photo_drafts import resolve
from postcardscene.photo_groups import Group, ready
from postcardscene.photo_picks import CHECK_BATCH
from postcardscene.presentations import ConfirmationError


@dataclass(frozen=True)
class Binding:
    group: Group
    ready: bool
    known: tuple


def eligible(session, folder, names):
    query = _eligible_images(folder.source_id).where(MediaItem.relative_path.in_(names))
    return tuple(
        sorted(
            (item.relative_path, item.size_bytes, item.mtime_ns)
            for item in session.scalars(query)
        )
    )


def bindings(session, content, policy):
    result = []
    for group in content.groups:
        folder = resolve(session, group.folder, policy)
        usable = bool(
            folder.source_id and ready(session.get(MediaCatalogState, folder.source_id))
        )
        known = eligible(session, folder, group.picks) if usable and group.picks else ()
        result.append(Binding(replace(group, folder=folder), usable, known))
    return tuple(result)


@dataclass(frozen=True)
class Probe:
    authority: int
    directory: int
    sample: tuple
    pinned: tuple
    photo: str
    # Display only. The existing preview proof signs the probe repr.
    unavailable: tuple[str, ...] = field(repr=False, compare=False)


class GroupFailure(ConfirmationError):
    def __init__(self, index, reason):
        super().__init__(reason)
        self.index = index
        self.reason = reason
        self.completed = ()


def _probe(client, deadline, index, binding, fit, coverage):
    folder = binding.group.folder
    names = binding.group.picks
    # Try the residual group first. A single representative then establishes
    # both original and residual eligibility without resampling any name.
    covered = {row[0] for row in binding.known} if coverage else set()
    batches = (
        (None,)
        if names is None
        else batched(sorted(names, key=covered.__contains__), CHECK_BATCH)
    )
    image = None
    pinned = []
    unavailable = []
    unsupported = False
    for batch in batches:
        reply = photos(
            "group",
            folder.path,
            folder.recursive,
            [fit, batch, image is not None],
            kind=folder.kind,
            deadline=deadline,
            client=client,
        )
        if reply.get("error") not in (None, "no_picks"):
            raise GroupFailure(index, reply["error"])
        pinned.extend(tuple(row) for row in reply.get("pinned", ()))
        if batch is not None:
            unavailable.extend(reply.get("missing", ()))
        unsupported |= bool(reply.get("unsupported"))
        if not image and reply.get("images"):
            image = reply["images"][0]
        if image and not covered:
            break
    if not image:
        raise GroupFailure(index, "unsupported" if unsupported else "no_picks")
    return Probe(
        reply["authority"],
        reply["directory"],
        tuple(image["item"]),
        tuple(pinned),
        image["photo"],
        tuple(unavailable),
    )


def probe_groups(rows, fit, deadline):
    whole = {row.group.folder for row in rows if row.group.picks is None}
    with closing(PhotoClient()) as client:
        completed = []
        try:
            for i, row in enumerate(rows):
                completed.append(
                    _probe(client, deadline, i, row, fit, row.group.folder in whole)
                )
        except GroupFailure as error:
            error.completed = tuple(completed)
            raise
        return tuple(completed)


@dataclass(frozen=True)
class Comparison:
    broad: int
    narrow: int
    covered: tuple[str, ...]
    evidence: str
    status: str
    choice: str | None
    ticket: str = ""

    @property
    def resolved(self):
        return self.status == "uncertain" or self.choice is not None


def _direction(left, right):
    if left.picks is not None:
        return False
    parent, child = left.folder, right.folder
    if parent.path == child.path:
        return right.picks is not None or parent.recursive and not child.recursive
    return parent.recursive and Path(child.path).is_relative_to(parent.path)


def _comparison(content, rows, probes, a, b):
    if probes[a].directory == probes[b].directory and (
        rows[a].group.folder.path != rows[b].group.folder.path
        or rows[a].group.folder.source_id != rows[b].group.folder.source_id
    ):
        return Comparison(a, b, (), "", "uncertain", None)
    if not _direction(rows[a].group, rows[b].group):
        a, b = b, a
        if not _direction(rows[a].group, rows[b].group):
            return None
    left, right = rows[a], rows[b]
    x, y = left.group.folder, right.group.folder
    live = probes[b]
    common = x.kind == y.kind and probes[a].authority == live.authority
    status = "uncertain"
    covered = ()
    if (
        common
        and right.group.picks is None
        and x.source_id is None
        and y.source_id is None
    ):
        status = "proven"
    if common and x == y and right.known:
        if not set(right.known) <= set(live.pinned):
            return Comparison(a, b, (), "", "disagreement", None)
        covered = tuple(row[0] for row in right.known)
        residual = set(right.group.picks) - set(covered)
        status = "partial" if residual and live.sample[0] not in residual else "proven"
    evidence = sha256(
        repr((left, right, status, live.pinned, live.sample, probes[a].sample)).encode()
    ).hexdigest()
    choice = next(
        (
            d.choice
            for d in content.decisions
            if (d.broad, d.narrow, d.evidence) == (a, b, evidence)
        ),
        None,
    )
    return Comparison(a, b, covered, evidence, status, choice)


def comparisons(content, rows, probes):
    result = []
    for a, b in combinations(range(len(rows)), 2):
        pair = _comparison(content, rows, probes, a, b)
        if pair:
            result.append(pair)
    return tuple(result)


def effective(rows, pairs):
    """Keep original positions on partial reduction, move whole replacements up."""
    groups = [row.group for row in rows]
    parents = {}
    for pair in pairs:
        if pair.choice != "broader" or pair.status != "proven":
            continue
        i = pair.narrow
        group = groups[i]
        remaining = tuple(n for n in group.picks or () if n not in pair.covered)
        if remaining:
            groups[i] = replace(group, picks=remaining)
        else:
            parents[i] = pair.broad
    order = {}
    for i in range(len(groups)):
        while i in parents:
            i = parents[i]
        order[i] = groups[i]
    return tuple(order.items())
