"""One reviewed photo operation per request. Never hold a session across IPC."""

import hmac
import secrets
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, replace
from functools import partial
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


def _read(book, session, expected):
    draft = book.load(session, expected.id, expected.revision)
    if draft.conflicts or draft.content.baseline is not None:
        raise Conflict("Review changed bindings.")
    return draft.content, bindings(session, draft.content, book.policy)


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
    with ExitStack() as stack:
        if convert:
            session, owner, warning = stack.enter_context(book.writer(nowait=True))
        else:
            session = stack.enter_context(book.database.transaction())
            owner = warning = None
        _, current = _read(book, session, expected)
        if current == rows:
            yield session, owner, warning
            return
    # Release the stale transaction before a separately revision-checked edit.
    changed = {i for i, row in enumerate(rows) if row != current[i]}
    _retain(book, expected, content, _without(content, changed))
    raise Conflict("Review changed bindings or coverage.")


def _without(content, indexes):
    return tuple(
        item
        for item in content.decisions
        if item.broad not in indexes and item.narrow not in indexes
    )


def _retain(book, expected, content, retained):
    if retained == content.decisions:
        return expected, content
    draft = book._edit(
        expected,
        lambda _, current: replace(current, decisions=retained),
        nowait=True,
    )
    return draft.summary, draft.content


def _adopt(book, expected, content, rows):
    groups = tuple(row.group for row in rows)
    changed = {i for i, group in enumerate(groups) if group != content.groups[i]}

    def pin(session, current):
        if _read(book, session, expected) != (content, rows):
            raise Conflict("Source changed during binding.")
        return replace(current, groups=groups, decisions=_without(current, changed))

    return book._edit(expected, pin, nowait=True)


def _observe(book, expected, content, rows, deadline):
    try:
        probes = probe_groups(rows, content.fit, deadline)
    except GroupFailure as error:
        if error.reason in ("no_picks", "unsupported"):
            _retain(book, expected, content, _without(content, {error.index}))
        raise
    pairs = comparisons(content, rows, probes)
    confirmed = {(p.broad, p.narrow) for p in pairs if p.choice}
    retained = tuple(d for d in content.decisions if (d.broad, d.narrow) in confirmed)
    expected, content = _retain(book, expected, content, retained)
    if any(p.status == "disagreement" for p in pairs):
        raise Conflict("Catalog and live coverage disagree. Refresh and review.")
    return expected, content, probes, pairs


def _review(book, expected, *, validate):
    deadline = monotonic() + 5
    with book.database.transaction() as session:
        content, rows = _read(book, session, expected)
    if validate:
        content.playable()
    if any(row.group != group for row, group in zip(rows, content.groups, strict=True)):
        draft = _adopt(book, expected, content, rows)
        expected, content = draft.summary, draft.content
    expected, content, probes, observed = _observe(
        book, expected, content, rows, deadline
    )
    pairs = tuple(
        replace(pair, ticket=_sign(book, expected.id, expected.revision, pair))
        for pair in observed
    )
    with _verified(book, expected, content, rows) as (session, _, _):
        refresh = _refresh(session, rows, probes)
    selected = effective(rows, pairs)
    proof = None
    if validate and all(pair.resolved for pair in pairs):
        proof = _sign(
            book,
            expected.id,
            expected.revision,
            content,
            rows,
            probes,
            pairs,
            selected,
            sorted(map(repr, refresh)),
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
    return result, content, rows, probes, refresh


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
    ticket = _sign(book, expected.id, expected.revision, replace(pair, ticket=""))
    if not _matches(ticket, pair.ticket) or pair.status == "uncertain":
        raise Conflict("Check overlap again.")
    if choice == "narrower":
        return book.remove(expected, pair.broad)
    if (
        choice not in ("both", "broader")
        or choice == "broader"
        and pair.status != "proven"
    ):
        raise d.DomainError("Cannot consolidate these choices.")
    decision = Decision(pair.broad, pair.narrow, choice, pair.evidence)

    def apply(session, content):
        retained = tuple(
            item
            for item in content.decisions
            if (item.broad, item.narrow) != (pair.broad, pair.narrow)
        )
        return replace(content, decisions=retained + (decision,))

    return book._edit(expected, apply)


def save(book, expected, proof):
    """Recheck live evidence once and consume exactly one revision with its graph."""
    result, content, rows, probes, refresh = _review(book, expected, validate=True)
    if not _matches(result.proof, proof):
        raise Conflict("Preview again.")
    settings = content.playable()
    with _verified(book, expected, content, rows, convert=True) as (
        session,
        owner,
        warning,
    ):
        if _refresh(session, rows, probes) != refresh:
            raise Conflict("Catalog changed.")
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
