"""Authenticated, revision-checked control operations. No filesystem media I/O."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import lru_cache
from time import time_ns

from sqlalchemy import delete, func, literal_column, select, tuple_, update
from sqlalchemy.exc import SQLAlchemyError

from postcardscene import domain as d
from postcardscene.accounts import Administrator
from postcardscene.backup.files import DB_NAME, MEMBER_LIMITS
from postcardscene.catalog import MediaCatalogState
from postcardscene.draft_snapshot import (
    MAX_BYTES,
    Content,
    decode,
    encode,
    read_target,
)
from postcardscene.draft_store import PhotoDraft, new_token
from postcardscene.filesystem_source import _absolute_path
from postcardscene.photo_groups import Folder, Group, approved_folder, mounted_conflicts
from postcardscene.photo_picks import validate_picks
from postcardscene.presentations import review_saved
from postcardscene.resource_health import inspect_resource
from postcardscene.settings import read_playback_settings

PAGE_SIZE = 10
# One existing listing fits the editor form even under percent encoding.
MAX_ADDITION = 512


class _Authority:
    """Process-local signatures expire even if earlier evidence returns."""

    def __init__(self):
        self.invalidate()

    def invalidate(self):
        # Even a cold review may already be probing. Identity also fences eviction.
        self.generation = object()
        self.issued_from = None
        self.digest = self.nonce = None

    def observe(self, digest, generation):
        # All mutations are serialized by the database writer.
        if self.generation is not generation:
            # Only peers of the current issuance can share its proof.
            if generation is self.issued_from and digest == self.digest:
                return self.nonce
            raise Conflict("Review expired. Check again.")
        if digest != self.digest:
            nonce = new_token()
            self.issued_from = generation
            self.generation = object()
            self.digest = digest
            self.nonce = nonce
        return self.nonce


@lru_cache(maxsize=256)
def authority(revision):
    # No choices or media. Eviction, like restart, invalidates the signatures.
    return _Authority()


class Conflict(d.DomainError):
    """Stop pending writes and reload current authority."""


class Revoked(Conflict):
    """The login was revoked after request authentication."""


class Unavailable(Conflict):
    """No readable draft is available to this owner."""


class StorageError(d.DomainError):
    """Recheck committed state before retrying."""


@dataclass(frozen=True)
class Summary:
    id: str
    revision: str
    name: str
    modified_ns: int


@dataclass(frozen=True)
class Draft:
    summary: Summary
    content: Content
    conflicts: tuple[int, ...]
    low_space: bool = False

    @property
    def blocked_groups(self):
        return {self.content.groups[i] for i in self.conflicts}


def database_bytes(session):
    connection = session.connection()
    return (
        connection.exec_driver_sql("PRAGMA page_count").scalar_one()
        * connection.exec_driver_sql("PRAGMA page_size").scalar_one()
    )


def approved(path, policy):
    if type(path) is not str or len(path) > 4096:
        raise d.DomainError("Choose an approved folder.")
    folder = _absolute_path(path)
    if not any(folder.is_relative_to(root) for root in policy.allowed_roots):
        raise d.DomainError("Choose an approved folder.")
    return str(folder)


def resolve(session, folder, policy):
    """Resolve provisional choices once per scope, never substitute a stale pin."""
    if approved(folder.path, policy) != folder.path:
        raise Conflict("Choose the folder again.")
    if folder.source_id is not None:
        if approved_folder(session, folder.source_id, policy) != folder:
            raise Conflict("Source changed. Remove and reselect it.")
        return folder
    matches = (
        select(d.Source.id)
        .join(MediaCatalogState)
        .where(
            d.Source.enabled,
            d.Source.kind == folder.kind,
            d.Source.configuration["path"].as_string() == folder.path,
            d.Source.configuration["recursive"].as_boolean() == folder.recursive,
            MediaCatalogState.last_result == "ready",
            MediaCatalogState.requested_generation
            <= MediaCatalogState.handled_request_generation,
            MediaCatalogState.scan_generation == MediaCatalogState.completed_generation,
        )
        .order_by(d.Source.id)
        .limit(8)
    )
    for identity in session.scalars(matches):
        try:
            return approved_folder(session, identity, policy)
        except d.DomainError:
            continue
    return folder


def copy_name(name):
    return ("Copy of " + name)[:128]


def copy_content(review, policy):
    """Return None if guided controls would lose an occurrence or setting."""
    if not review or not review.groups:
        return None
    first = review.groups[0].saved.choices
    groups = []
    try:
        for item in review.groups:
            saved = item.saved
            choices = saved.choices
            if (choices.fit, choices.dwell) != (first.fit, first.dwell):
                return None
            if approved(choices.path, policy) != choices.path:
                return None
            groups.append(saved.group)
        content = Content(
            copy_name(first.name),
            str(first.dwell),
            first.fit,
            first.mode,
            tuple(groups),
        )
        encode(content)
        return content
    except ValueError:
        return None


def _without(content, indexes):
    return tuple(
        item
        for item in content.decisions
        if item.broad not in indexes and item.narrow not in indexes
    )


class Drafts:
    """One authenticated caller. Supply the current revocable session on every request."""

    def __init__(self, database, policy, login, *, login_context=None):
        self.database = database
        self.policy = policy
        self.login = login
        self.login_context = login_context

    def owner(self, session):
        identity = session.scalar(
            select(Administrator.id).where(Administrator.session_id == self.login)
        )
        if identity is None:
            raise Revoked("Sign in again.")
        return identity

    @contextmanager
    def writer(self, *, cleanup=False, nowait=False):
        health = inspect_resource("durable_state", self.database.path)
        if not cleanup and health.state not in ("healthy", "warning"):
            raise StorageError("Check available database space.")
        try:
            with self.database.transaction(write=True, nowait=nowait) as session:
                before = database_bytes(session)
                yield session, self.owner(session), health.state == "warning"
                session.flush()
                if database_bytes(session) > max(before, MEMBER_LIMITS[DB_NAME]):
                    raise StorageError("Database exceeds the backup limit.")
        except SQLAlchemyError:
            raise StorageError("Write failed. Check database health.") from None

    def page(self, after=None, *, previous=False):
        with self.database.transaction() as session:
            return self.page_with_targets(session, after, previous=previous)[0]

    def page_with_targets(self, session, after=None, *, previous=False):
        """Read one indexed page and project only its original-target metadata."""
        query = select(
            PhotoDraft.id,
            PhotoDraft.revision,
            PhotoDraft.name,
            PhotoDraft.modified_ns,
            literal_column("rowid"),
            func.typeof(PhotoDraft.payload),
        ).where(PhotoDraft.owner == self.owner(session), PhotoDraft.kind == "photo")
        key = tuple_(PhotoDraft.modified_ns, PhotoDraft.id)
        if after:
            cursor = (after.modified_ns, after.id)
            query = query.where(key > cursor if previous else key < cursor)
        order = (PhotoDraft.modified_ns, PhotoDraft.id)
        if not previous:
            order = tuple(column.desc() for column in order)
        rows = session.execute(query.order_by(*order).limit(PAGE_SIZE))
        page = []
        targets = {}
        # Open each BLOB on the same SQLite snapshot as its rowid. SQL JSON
        # extraction or substr() can materialize entire multi-MiB values.
        raw = session.connection().connection.driver_connection
        for *fields, rowid, kind in rows:
            summary = Summary(*fields)
            page.append(summary)
            if kind != "blob":
                continue
            with raw.blobopen("photo_draft", "payload", rowid, readonly=True) as blob:
                try:
                    targets[summary.id] = read_target(blob, summary.name)
                except ValueError:
                    continue
        return tuple(reversed(page) if previous else page), targets

    def _snapshot(self, session, summary, content, warning=False):
        conflicts = mounted_conflicts(session, content.groups)
        for i, group in enumerate(content.groups):
            try:
                if group.folder.source_id is None:
                    approved(group.folder.path, self.policy)
                else:
                    resolve(session, group.folder, self.policy)
            except ValueError:
                conflicts.add(i)
        return Draft(summary, content, tuple(sorted(conflicts)), warning)

    def load(self, session, identity, revision=None):
        row = session.scalar(
            select(PhotoDraft).where(
                PhotoDraft.id == identity,
                PhotoDraft.kind == "photo",
                PhotoDraft.owner == self.owner(session),
                func.length(PhotoDraft.payload) <= MAX_BYTES,
            )
        )
        if row is None:
            raise Unavailable(
                "This draft is no longer available. Check Drafts and saved presentations."
            )
        if revision is not None and row.revision != revision:
            raise Conflict("Draft changed. Compare with the latest version.")
        summary = Summary(row.id, row.revision, row.name, row.modified_ns)
        return self._snapshot(session, summary, decode(row.name, row.payload))

    def current(self, session, identity, cached):
        """Reuse decoded content only while owner and revision still match."""
        if cached is not None and cached.summary.id == identity:
            match = self.match(self.owner(session), cached.summary)
            if session.scalar(select(PhotoDraft.id).where(*match)):
                return cached
        return self.load(session, identity)

    def resume(self, identity):
        with self.database.transaction() as session:
            draft = self.load(session, identity)
        if draft.conflicts:
            latest, _ = self.retire(draft.summary, draft.blocked_groups)
            return latest
        return draft

    def retire(
        self, expected, blocked=frozenset(), *, valid=None, affected=(), generation=None
    ):
        """Retire conflicts against current choices, preserving concurrent edits.

        Only an uninterrupted review may carry its probes into the revision
        created here by removing obsolete decisions.
        """
        with self.writer(cleanup=True) as (session, owner, warning):
            latest = self.load(session, expected.id)
            groups = latest.content.groups
            blocked = blocked | latest.blocked_groups

            def keep(item):
                broad, narrow = groups[item.broad], groups[item.narrow]
                if broad in blocked or narrow in blocked:
                    return False
                return valid is None or valid(broad, narrow, item.evidence)

            decisions = tuple(filter(keep, latest.content.decisions))
            stale = latest.summary.revision != expected.revision
            state = authority(latest.summary.revision)
            interrupted = stale or state.generation is not generation
            changed = decisions != latest.content.decisions
            # A stale review alone says nothing about a newer review's evidence.
            if not stale or changed or not blocked.union(affected).isdisjoint(groups):
                state.invalidate()
            if changed:
                updated = replace(latest.content, decisions=decisions)
                latest = self._replace(session, owner, latest.summary, updated, warning)
            if interrupted:
                return latest, None
            return latest, authority(latest.summary.revision).generation

    def create(self, *, copy=None):
        with self.writer() as (session, owner, warning):
            if copy is None:
                content = Content(
                    "", str(read_playback_settings(session).default_scene_dwell_seconds)
                )
            else:
                content = copy_content(copy, self.policy)
                if content is None or review_saved(session, copy.id) != copy:
                    raise Conflict("Review the original again.")
            return self._insert(session, owner, content, warning)

    def _insert(self, session, owner, content, warning):
        summary = Summary(new_token(), new_token(), content.name, time_ns())
        session.add(
            PhotoDraft(
                id=summary.id,
                owner=owner,
                revision=summary.revision,
                modified_ns=summary.modified_ns,
                name=summary.name,
                payload=encode(content),
            )
        )
        return Draft(summary, content, (), warning)

    @staticmethod
    def match(owner, expected):
        return (
            PhotoDraft.id == expected.id,
            PhotoDraft.kind == "photo",
            PhotoDraft.owner == owner,
            PhotoDraft.revision == expected.revision,
        )

    def consume(self, session, owner, expected):
        if (
            session.execute(
                delete(PhotoDraft).where(*self.match(owner, expected))
            ).rowcount
            != 1
        ):
            raise Conflict("Draft changed or missing. Check Presentations.")

    def delete(self, expected):
        with self.writer(cleanup=True) as (session, owner, _):
            self.consume(session, owner, expected)

    def _edit(self, expected, change, *, cleanup=False, nowait=False):
        original = None
        try:
            with self.writer(cleanup=cleanup, nowait=nowait) as (
                session,
                owner,
                warning,
            ):
                original = self.load(session, expected.id, expected.revision)
                content = original.content
                if original.conflicts:
                    authority(expected.revision).invalidate()
                    content = replace(
                        content, decisions=_without(content, original.conflicts)
                    )
                updated = change(session, content)
                return self._replace(session, owner, expected, updated, warning)
        except d.DomainError:
            if original and original.conflicts:
                self.retire(expected, original.blocked_groups)
            raise

    def _replace(self, session, owner, expected, content, warning):
        summary = Summary(expected.id, new_token(), content.name, time_ns())
        draft = self._snapshot(session, summary, content, warning)
        if draft.conflicts and content.decisions:
            content = replace(content, decisions=_without(content, draft.conflicts))
            draft = replace(draft, content=content)
        query = (
            update(PhotoDraft)
            .where(*self.match(owner, expected))
            .values(
                revision=summary.revision,
                modified_ns=summary.modified_ns,
                name=summary.name,
                payload=encode(content),
            )
        )
        if session.execute(query).rowcount != 1:
            raise Conflict("Draft changed or missing.")
        return draft

    def change(self, expected, **settings):
        if not settings or settings.keys() - {"name", "seconds", "fit", "mode"}:
            raise d.DomainError("Unknown draft setting.")
        return self._edit(expected, lambda _, content: replace(content, **settings))

    def rename(self, expected, name):
        return self.change(expected, name=name)

    def remove(self, expected, index, name=None):
        return self._edit(
            expected, lambda _, content: content.remove(index, name), cleanup=True
        )

    def add(self, expected, kind, path, *, recursive=False, picks=None):
        if (
            kind not in ("local_directory", "mounted_directory")
            or type(recursive) is not bool
        ):
            raise d.DomainError("Choose a storage kind and recursion setting.")
        if picks is not None and (
            recursive or not validate_picks(picks, limit=MAX_ADDITION)
        ):
            raise d.DomainError("Choose direct photos.")
        scope = Folder(None, kind, approved(path, self.policy), recursive, None)

        def append(session, content):
            matching = {
                g.folder
                for g in content.groups
                if replace(g.folder, source_id=None, instance=None) == scope
            }
            if len(matching) > 1:
                raise Conflict("Choose a specific Source.")
            folder = (
                next(iter(matching))
                if matching
                else resolve(session, scope, self.policy)
            )
            if folder.source_id is not None:
                resolve(session, folder, self.policy)
            group = Group(folder, None if picks is None else tuple(picks))
            if kind == "local_directory":
                blocked = mounted_conflicts(session, (*content.groups, group))
                if len(content.groups) in blocked:
                    raise Conflict("Choose Network for mounted folders.")
            return content.add(group)

        return self._edit(expected, append)
