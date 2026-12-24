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
from postcardscene.photo_drafts import (
    Conflict,
    Summary,
    _without,
    approved,
    authority,
    copy_content,
)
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
    MissingDependency,
    activate_review,
    check_batch,
    compose_groups,
    inspect_saved,
    review_saved,
)
from postcardscene.saved_configuration import (
    saved_baseline,
    scene_fingerprint,
    selection_identity,
)
from postcardscene.settings import read_playback_settings, select_sequence

_PROCESS_KEY = secrets.token_bytes(32)


def _sign(book, *values):
    return hmac.digest(
        _PROCESS_KEY, repr((book.login, book.login_context, values)).encode(), "sha256"
    ).hex()


@dataclass(frozen=True)
class Preview:
    summary: Summary
    comparisons: tuple
    groups: tuple
    samples: tuple
    proof: str | None
    recovery: bool


def _matches(expected, supplied):
    return (
        expected is not None
        and type(supplied) is str
        and TOKEN.fullmatch(supplied)
        and hmac.compare_digest(expected, supplied)
    )


class _Changed(Conflict):
    def __init__(self, blocked, valid=None):
        super().__init__(
            "A location or the draft changed. Resume in a new tab and reselect changed locations."
        )
        self.blocked = blocked
        self.valid = valid


def _read(book, session, expected):
    draft = book.load(session, expected.id, expected.revision)
    if draft.conflicts:
        raise _Changed(draft.blocked_groups)
    return draft.content, bindings(session, draft.content, book.policy)


@contextmanager
def _guard_changes(book, expected):
    # Retire authority only after releasing the read snapshot or rolling back
    # conversion. A failed conversion must never roll back the retirement.
    try:
        yield
    except _Changed as change:
        book.retire(expected, change.blocked, valid=change.valid)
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
def _verified(book, expected, content, rows, *, valid=None, convert=False):
    """Hold verified database state through conversion, never through media reads."""
    with _guard_changes(book, expected), ExitStack() as stack:
        if convert:
            session, owner, warning = stack.enter_context(book.writer(nowait=True))
        else:
            # Serialize nonce rotation with Decide after IPC. No durable writes.
            session = stack.enter_context(book.database.transaction(write=True))
            owner = warning = None
        draft = book.load(session, expected.id)
        stale = draft.summary.revision != expected.revision
        blocked = draft.blocked_groups
        if stale:
            blocked.update(book._snapshot(session, expected, content).blocked_groups)
        if not blocked:
            current = bindings(session, content, book.policy)
            blocked = {row.group for i, row in enumerate(rows) if row != current[i]}
        if blocked or stale:
            raise _Changed(blocked, valid)
        if draft.content != content:
            raise Conflict("Draft changed. Compare with the latest version.")
        yield session, owner, warning


def _validation(content, pairs, failed=None):
    # Compare original choices, not positions. A concurrent removal may
    # have shifted both indexes, and an earlier ticket may just have won.
    positions = {group: i for i, group in enumerate(content.groups)}
    evidence = {(p.broad, p.narrow): p.evidence for p in pairs}

    def valid(broad, narrow, digest):
        if broad not in positions or narrow not in positions:
            return True
        key = positions[broad], positions[narrow]
        if failed is not None and min(key) > failed:
            return True
        return evidence.get(key) == digest

    return valid


def _adopt(book, expected, content, rows):
    groups = tuple(row.group for row in rows)
    changed = {i for i, group in enumerate(groups) if group != content.groups[i]}

    def pin(session, current):
        _, verified = _read(book, session, expected)
        if verified != rows:
            raise _Changed(
                {content.groups[i] for i, row in enumerate(rows) if row != verified[i]}
            )
        return replace(current, groups=groups, decisions=_without(current, changed))

    return book._edit(expected, pin, nowait=True)


def _observe(book, expected, content, rows, deadline, generation):
    try:
        probes = probe_groups(rows, content.fit, deadline)
    except GroupFailure as error:
        # Keep verified pairs and untouched choices. An interrupted pair cannot
        # substantiate an earlier decision from the completed half alone.
        pairs = comparisons(content, rows[: len(error.completed)], error.completed)
        book.retire(
            expected,
            valid=_validation(content, pairs, error.index),
            affected=(content.groups[error.index],),
        )
        raise
    pairs = comparisons(content, rows, probes)
    valid = _validation(content, pairs)
    disagreement = {
        content.groups[i]
        for p in pairs
        if p.status == "disagreement"
        for i in (p.broad, p.narrow)
    }
    if disagreement or any(
        not valid(content.groups[d.broad], content.groups[d.narrow], d.evidence)
        for d in content.decisions
    ):
        latest, generation = book.retire(
            expected, valid=valid, affected=disagreement, generation=generation
        )
        if disagreement:
            raise Conflict("Catalog and live coverage disagree. Refresh and review.")
        if generation is None or latest.conflicts:
            raise Conflict("Draft changed. Resume and review again.")
        expected, content = latest.summary, latest.content
    return expected, content, probes, pairs, valid, generation


class TargetConflict(d.DomainError):
    """The edit can still be reviewed as a separate presentation."""


def _require_selection(session):
    # SQLite could assign a dangling selected ID to the new Sequence.
    try:
        selection_identity(session)
    except d.DomainError as exc:
        raise d.DomainError(
            "The selected presentation is missing. Repair the frame selection, "
            "then preview again. Your draft is still available."
        ) from exc


def _conflicted(session, baseline):
    if baseline is None:
        return False
    identity = baseline[0]
    try:
        return (
            read_playback_settings(session).active_sequence_id == identity
            or saved_baseline(session, identity) != baseline
        )
    except d.DomainError:
        return True


def _review(book, expected, *, validate):
    deadline = monotonic() + 5
    generation = authority(expected.revision).generation
    with _guard_changes(book, expected), book.database.transaction() as session:
        content, rows = _read(book, session, expected)
    if validate:
        content.playable()
    if any(row.group != group for row, group in zip(rows, content.groups, strict=True)):
        with _guard_changes(book, expected):
            draft = _adopt(book, expected, content, rows)
        expected, content = draft.summary, draft.content
        generation = authority(expected.revision).generation
    expected, content, probes, observed, valid, generation = _observe(
        book, expected, content, rows, deadline, generation
    )
    observation = _sign(book, rows, probes, observed)
    with _verified(book, expected, content, rows, valid=valid) as (session, _, _):
        if validate:
            _require_selection(session)
        recovery = validate and _conflicted(session, content.baseline)
        refresh = _refresh(session, rows, probes)
        digest = _sign(book, observation, sorted(map(repr, refresh)))
        nonce = authority(expected.revision).observe(digest, generation)
    pairs = tuple(
        replace(pair, ticket=_sign(book, expected.id, expected.revision, nonce, pair))
        for pair in observed
    )
    selected = effective(rows, pairs)
    proof = None
    if validate and all(pair.resolved for pair in pairs):
        proof = _sign(
            book,
            "save-copy" if recovery else "save",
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
        tuple(
            (probes[i].sample, probes[i].photo, probes[i].unavailable)
            for i, _ in selected
        ),
        proof,
        recovery,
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
    nonce = authority(expected.revision).nonce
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
        if authority(expected.revision).nonce != nonce:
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


def save(book, expected, proof, *, as_copy=False):
    """Save and return the sequence ID and storage warning."""
    identity, _, warning = save_with_instance(book, expected, proof, as_copy=as_copy)
    return identity, warning


def save_with_instance(book, expected, proof, *, as_copy=False):
    """Capture the destination instance before a later writer can reuse its ID."""
    result, content, rows, probes, refresh, nonce = _review(
        book, expected, validate=True
    )

    settings = content.playable()
    with _verified(book, expected, content, rows, convert=True) as (
        session,
        owner,
        warning,
    ):
        _require_selection(session)
        changed = _refresh(session, rows, probes) ^ refresh
        if changed:
            raise _Changed({row.group for row in rows if row.group.folder in changed})
        if not as_copy and (result.recovery or _conflicted(session, content.baseline)):
            raise TargetConflict(
                "The original or frame selection changed. Preview again to save a separate copy."
            )
        if (
            result.recovery != as_copy
            or not _matches(result.proof, proof)
            or authority(expected.revision).nonce != nonce
        ):
            raise Conflict("Preview again.")
        target = content.baseline[0] if content.baseline and not as_copy else None
        identity = compose_groups(
            session, result.groups, refresh=refresh, target=target, **settings
        )
        instance = d.get_sequence(session, identity).instance
        book.consume(session, owner, expected)
    return identity, instance, warning


def edit_proof(book, saved):
    """Bind Edit to reviewed configuration, independent of media availability."""
    return _sign(book, "edit", saved.baseline)


def start_edit(book, identity, proof):
    """Create independent work only from the still-reviewed inactive target."""
    if type(identity) is not int or not 0 < identity < 2**63:
        raise Conflict("Invalid presentation identity.")
    with book.writer() as (session, owner, warning):
        saved = review_saved(session, identity)
        if (
            not saved
            or saved.active == saved.id
            or not _matches(edit_proof(book, saved), proof)
        ):
            raise Conflict("Review the inactive presentation again.")
        content = copy_content(saved, book.policy)
        if content is None:
            raise Conflict("Unsupported presentation.")
        content = replace(
            content, name=saved.groups[0].saved.choices.name, baseline=saved.baseline
        )
        return book._insert(session, owner, content, warning)


def copy_proof(book, saved):
    """Bind the rendered copy action to this login and snapshot."""
    return _sign(book, "copy", saved)


def saved_review(book, identity):
    with book.database.transaction() as session:
        return review_in_session(book, session, identity)


def review_in_session(book, session, identity):
    """Keep display context and the signed review in the same read snapshot."""
    book.owner(session)
    saved = inspect_saved(session, identity)
    if isinstance(saved, MissingDependency):
        raise Conflict(saved.guidance)
    if not saved:
        raise Conflict("Unsupported presentation.")
    for group in saved.groups:
        path = group.saved.choices.path
        if approved(path, book.policy) != path:
            raise Conflict("Check approved folders.")
    return saved, _sign(book, "show", saved)


def scene_choice(book, session, identity):
    """Bind the offered Scene graph to the reviewing login."""
    return f"{identity}." + _sign(
        book, "scene-choice", scene_fingerprint(session, identity)
    )


def advanced_edit_proof(book, session, identity):
    """Bind the stored Advanced form to this login, including selected targets."""
    try:
        baseline = saved_baseline(session, identity)
    except d.DomainError as exc:
        raise Conflict("Sequence or selection unavailable.") from exc
    return _sign(book, "advanced-edit", baseline)


def check_advanced_edit(book, session, identity, proof):
    """Recheck in the serialized writer even after a successful draft check."""
    book.owner(session)
    if not _matches(advanced_edit_proof(book, session, identity), proof):
        raise Conflict("Sequence review changed.")


def _selection_proof(book, session, identity):
    baseline = (
        saved_baseline(session, identity) if identity else selection_identity(session)
    )
    return _sign(book, "advanced-select", identity, baseline)


def selection_option(book, session, identity):
    """Sign one Advanced choice, including deliberate Idle."""
    return f"{identity or 0}.{_selection_proof(book, session, identity)}"


def activate_option(book, option):
    """Advanced allows disabled and non-guided configurations."""
    key, _, proof = option.partition(".")
    identity = int(key)
    if key != str(identity) or not 0 <= identity < 2**63:
        raise Conflict("Invalid selection.")
    with book.database.transaction(write=True) as session:
        book.owner(session)
        expected = _selection_proof(book, session, identity or None)
        if not _matches(expected, proof):
            raise Conflict("Selection changed.")
        select_sequence(session, identity or None)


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


class Selected(Conflict):
    """The target must be deselected before removal."""


def delete_proof(book, baseline):
    """Bind confirmation to the stored graph and reviewed selection."""
    return _sign(book, "delete-saved", baseline)


def review_deletion(book, session, identity):
    """Review stored configuration only, independent of media or playability."""
    if session.get(d.Sequence, identity) is None:
        raise Conflict("This saved presentation no longer exists.")
    try:
        selected = selection_identity(session)
    except d.DomainError as exc:
        raise Conflict(
            "Current selection unavailable. Ask your administrator to repair the frame selection."
        ) from exc
    if selected and selected[0] == identity:
        raise Selected
    try:
        baseline = saved_baseline(session, identity)
    except d.DomainError as exc:
        raise Conflict(
            "Saved configuration is incomplete. Repair it before deleting."
        ) from exc
    return delete_proof(book, baseline)


def delete_saved(book, identity, proof):
    """Commit one reviewed inactive removal, without draft or media writes."""
    stale = "Confirmation expired or changed. Review the saved presentation and confirm again."
    if type(identity) is not int or not 0 < identity < 2**63:
        raise Conflict(stale)
    if type(proof) is not str or not TOKEN.fullmatch(proof):
        raise Conflict(stale)
    with book.database.transaction(write=True, nowait=True) as session:
        book.owner(session)
        expected = review_deletion(book, session, identity)
        if not _matches(expected, proof):
            raise Conflict(stale)
        d.remove_sequence(session, identity)
