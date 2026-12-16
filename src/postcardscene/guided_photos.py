"""One reviewed photo operation per request. Never hold a session across IPC."""

import hmac
import secrets
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, replace
from functools import lru_cache, partial
from threading import Lock
from time import monotonic

from postcardscene import domain as d
from postcardscene.draft_snapshot import TOKEN, Decision
from postcardscene.photo_client import PhotoClient, photos
from postcardscene.photo_drafts import Conflict, Summary, approved
from postcardscene.photo_overlap import (
    GroupFailure,
    bindings,
    comparisons,
    effective,
    eligible,
    probe_groups,
)
from postcardscene.presentations import (
    ConfirmationError,
    activate_review,
    check_batch,
    compose_groups,
    review_saved,
)

_PROCESS_KEY = secrets.token_bytes(32)


def _sign(book, *values):
    return hmac.digest(
        _PROCESS_KEY, repr((book.login, values)).encode(), "sha256"
    ).hex()


@dataclass(frozen=True)
class Preview:
    summary: Summary
    comparisons: tuple
    groups: tuple
    samples: tuple
    proof: str | None


def _matches(expected, supplied):
    return (
        expected is not None
        and type(supplied) is str
        and TOKEN.fullmatch(supplied)
        and hmac.compare_digest(expected, supplied)
    )


class _Authority:
    """Process-local signatures expire even if earlier evidence returns."""

    def __init__(self):
        self.lock = Lock()
        self.digest = None
        self.nonce = None

    def observe(self, digest):
        with self.lock:
            if digest != self.digest:
                self.digest = digest
                self.nonce = secrets.token_hex(32) if digest else None
            return self.nonce


@lru_cache(maxsize=256)
def _authority(revision):
    # No choices or media. Eviction, like restart, invalidates the signatures.
    return _Authority()


class _Changed(Conflict):
    def __init__(self, content, indexes):
        super().__init__("Review changed bindings or coverage.")
        self.content = content
        self.indexes = indexes


def _read(book, session, expected):
    draft = book.load(session, expected.id, expected.revision)
    if draft.conflicts:
        raise _Changed(draft.content, draft.conflicts)
    if draft.content.baseline is not None:
        raise Conflict("Review changed bindings.")
    return draft.content, bindings(session, draft.content, book.policy)


@contextmanager
def _guard_changes(book, expected):
    # Retire authority only after releasing the read snapshot or rolling back
    # conversion. A failed conversion must never roll back the retirement.
    try:
        yield
    except _Changed as change:
        content = change.content
        _retire(book, expected, content, _without(content, change.indexes))
        raise


def _refresh(session, rows, probes):
    # A ready catalog may predate the sampled file. Clone such scopes too.
    return frozenset(
        row.group.folder
        for row, probe in zip(rows, probes, strict=True)
        if row.ready
        and probe.sample not in eligible(session, row.group.folder, [probe.sample[0]])
    )


@contextmanager
def _verified(book, expected, content, rows, *, convert=False):
    """Hold verified database state through conversion, never through media reads."""
    with _guard_changes(book, expected), ExitStack() as stack:
        if convert:
            session, owner, warning = stack.enter_context(book.writer(nowait=True))
        else:
            session = stack.enter_context(book.database.transaction())
            owner = warning = None
        draft = book.load(session, expected.id)
        conflicts = (
            book._snapshot(session, expected, content).conflicts
            if draft.summary.revision != expected.revision
            else draft.conflicts
        )
        if conflicts:
            raise _Changed(content, conflicts)
        current = bindings(session, content, book.policy)
        if current != rows:
            raise _Changed(
                content, {i for i, row in enumerate(rows) if row != current[i]}
            )
        if draft.summary.revision != expected.revision:
            raise Conflict("Draft changed.")
        yield session, owner, warning


def _without(content, indexes):
    return tuple(
        item
        for item in content.decisions
        if item.broad not in indexes and item.narrow not in indexes
    )


def _retire(book, expected, content, retained):
    # A winning edit already rotated the revision. Remove only decisions it
    # inherited from the obsolete review, even if a removal shifted indexes.
    obsolete = {d.evidence for d in content.decisions if d not in retained}
    _authority(expected.revision).observe(None)
    if not obsolete:
        return expected, content
    with book.writer(cleanup=True) as (session, owner, warning):
        latest = book.load(session, expected.id)
        stale = latest.summary.revision != expected.revision
        decisions = tuple(
            d for d in latest.content.decisions if d.evidence not in obsolete
        )
        if not stale or decisions != latest.content.decisions:
            updated = replace(latest.content, decisions=decisions)
            latest = book._replace(session, owner, latest.summary, updated, warning)
    if stale:
        raise Conflict("Draft changed. Resume and review again.")
    return latest.summary, latest.content


def _adopt(book, expected, content, rows):
    groups = tuple(row.group for row in rows)
    changed = {i for i, group in enumerate(groups) if group != content.groups[i]}

    def pin(session, current):
        _, verified = _read(book, session, expected)
        if verified != rows:
            raise _Changed(
                content, {i for i, row in enumerate(rows) if row != verified[i]}
            )
        return replace(current, groups=groups, decisions=_without(current, changed))

    return book._edit(expected, pin, nowait=True)


def _observe(book, expected, content, rows, deadline):
    try:
        probes = probe_groups(rows, content.fit, deadline)
    except GroupFailure as error:
        # Keep verified pairs and untouched choices. An interrupted pair cannot
        # substantiate an earlier decision from the completed half alone.
        pairs = comparisons(content, rows[: len(error.completed)], error.completed)
        confirmed = {(p.broad, p.narrow) for p in pairs if p.choice}
        retained = tuple(
            d
            for d in content.decisions
            if (d.broad, d.narrow) in confirmed or min(d.broad, d.narrow) > error.index
        )
        _retire(book, expected, content, retained)
        raise
    pairs = comparisons(content, rows, probes)
    confirmed = {(p.broad, p.narrow) for p in pairs if p.choice}
    retained = tuple(d for d in content.decisions if (d.broad, d.narrow) in confirmed)
    disagreement = any(p.status == "disagreement" for p in pairs)
    if disagreement or retained != content.decisions:
        expected, content = _retire(book, expected, content, retained)
        if disagreement:
            raise Conflict("Catalog and live coverage disagree. Refresh and review.")
    return expected, content, probes, pairs


def _review(book, expected, *, validate):
    deadline = monotonic() + 5
    with _guard_changes(book, expected), book.database.transaction() as session:
        content, rows = _read(book, session, expected)
    if validate:
        content.playable()
    if any(row.group != group for row, group in zip(rows, content.groups, strict=True)):
        with _guard_changes(book, expected):
            draft = _adopt(book, expected, content, rows)
        expected, content = draft.summary, draft.content
    expected, content, probes, observed = _observe(
        book, expected, content, rows, deadline
    )
    with _verified(book, expected, content, rows) as (session, _, _):
        refresh = _refresh(session, rows, probes)
    digest = _sign(book, rows, probes, observed, sorted(map(repr, refresh)))
    nonce = _authority(expected.revision).observe(digest)
    pairs = tuple(
        replace(pair, ticket=_sign(book, expected.id, expected.revision, nonce, pair))
        for pair in observed
    )
    selected = effective(rows, pairs)
    proof = None
    if validate and all(pair.resolved for pair in pairs):
        proof = _sign(
            book,
            expected.id,
            expected.revision,
            nonce,
            content,
            digest,
            selected,
        )
    result = Preview(
        expected,
        pairs,
        tuple(group for _, group in selected),
        tuple((probes[i].sample, probes[i].photo) for i, _ in selected),
        proof,
    )
    if monotonic() >= deadline:
        raise ConfirmationError("timeout")
    return result, content, rows, probes, refresh, nonce


def preview(book, expected):
    """Unresolved comparisons are reviewable, but carry no conversion proof."""
    return _review(book, expected, validate=True)[0]


def compare(book, expected):
    """Evaluate overlap on addition even with incomplete playback fields."""
    result = _review(book, expected, validate=False)[0]
    if result.summary.revision != expected.revision:
        raise Conflict("Draft updated. Resume and compare again.")
    return result.comparisons


def decide(book, expected, pair, choice):
    """Keep narrower removes the broader intent. Other choices remain reversible."""
    nonce = _authority(expected.revision).nonce
    ticket = _sign(
        book, expected.id, expected.revision, nonce, replace(pair, ticket="")
    )
    if not _matches(ticket, pair.ticket) or pair.status == "uncertain":
        raise Conflict("Check overlap again.")

    if (
        choice not in ("both", "broader", "narrower")
        or choice == "broader"
        and pair.status != "proven"
    ):
        raise d.DomainError("Cannot consolidate these choices.")
    decision = Decision(pair.broad, pair.narrow, choice, pair.evidence)

    def apply(session, content):
        if _authority(expected.revision).nonce != nonce:
            raise Conflict("Check overlap again.")
        if choice == "narrower":
            return content.remove(pair.broad)
        retained = tuple(
            item
            for item in content.decisions
            if (item.broad, item.narrow) != (pair.broad, pair.narrow)
        )
        return replace(content, decisions=retained + (decision,))

    return book._edit(expected, apply, cleanup=choice == "narrower")


def save(book, expected, proof):
    """Recheck live evidence once and consume exactly one revision with its graph."""
    result, content, rows, probes, refresh, nonce = _review(
        book, expected, validate=True
    )
    if not _matches(result.proof, proof):
        raise Conflict("Preview again.")
    settings = content.playable()
    with _verified(book, expected, content, rows, convert=True) as (
        session,
        owner,
        warning,
    ):
        changed = _refresh(session, rows, probes) ^ refresh
        if changed:
            raise _Changed(
                content,
                {i for i, row in enumerate(rows) if row.group.folder in changed},
            )
        if _authority(expected.revision).nonce != nonce:
            raise Conflict("Preview again.")
        identity = compose_groups(session, result.groups, refresh=refresh, **settings)
        book.consume(session, owner, expected)
    return identity, warning


def saved_review(book, identity):
    with book.database.transaction() as session:
        book.owner(session)
        saved = review_saved(session, identity)
        if not saved:
            raise Conflict("Unsupported presentation.")
        for group in saved.groups:
            path = group.saved.choices.path
            if approved(path, book.policy) != path:
                raise Conflict("Check approved folders.")
        return saved, _sign(book, saved)


def show(book, identity, proof):
    """Explicit selection only. Playback and Sleep remain runtime decisions."""
    deadline = monotonic() + 5
    review, current = saved_review(book, identity)
    if not _matches(current, proof):
        raise Conflict("Review again.")
    with closing(PhotoClient()) as client:
        activate_review(
            book.database,
            review,
            partial(check_batch, photos, client),
            deadline=deadline,
            authorize=book.owner,
        )
