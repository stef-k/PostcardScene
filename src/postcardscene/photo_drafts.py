"""Authenticated, revision-checked control operations. No filesystem media I/O."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from itertools import chain
from pathlib import Path
from time import time_ns

from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.exc import SQLAlchemyError

from postcardscene import domain as d
from postcardscene.accounts import Administrator
from postcardscene.backup.files import DB_NAME, MEMBER_LIMITS
from postcardscene.catalog import MediaCatalogState
from postcardscene.draft_snapshot import MAX_BYTES, Content, decode, encode
from postcardscene.draft_store import PhotoDraft, new_token
from postcardscene.filesystem_source import _absolute_path
from postcardscene.photo_groups import Folder, Group, approved_folder
from postcardscene.photo_picks import validate_picks
from postcardscene.presentations import review_saved
from postcardscene.resource_health import inspect_resource
from postcardscene.settings import read_playback_settings

PAGE_SIZE = 10
# One existing listing fits the editor form even under percent encoding.
MAX_ADDITION = 512


class Conflict(d.DomainError):
    """Stop pending writes and reload current authority."""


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


def mounted_conflicts(session, groups):
    """Declared network locations remain reserved even when disabled or offline."""
    local = {
        i: (Path(g.folder.path), g.folder.recursive and g.picks is None)
        for i, g in enumerate(groups)
        if g.folder.kind == "local_directory"
    }
    if not local:
        return set()
    declared = select(d.Source.configuration["path"].as_string()).where(
        d.Source.kind == "mounted_directory"
    )
    pending = (g.folder.path for g in groups if g.folder.kind == "mounted_directory")
    conflicts = set()
    for path in chain(pending, session.scalars(declared)):
        try:
            mount = _absolute_path(path)
        except ValueError:
            continue
        for index, (folder, recursive) in local.items():
            if (
                folder.is_relative_to(mount)
                or recursive
                and mount.is_relative_to(folder)
            ):
                conflicts.add(index)
    return conflicts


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
            folder = Folder(
                saved.source_id,
                saved.kind,
                approved(choices.path, policy),
                choices.recursive,
                saved.instance,
            )
            if folder.path != choices.path:
                return None
            groups.append(Group(folder, choices.picks))
        content = Content(
            ("Copy of " + first.name)[:128],
            str(first.dwell),
            first.fit,
            first.mode,
            tuple(groups),
        )
        encode(content)
        return content
    except ValueError:
        return None


class Drafts:
    """One authenticated caller. Supply the current revocable session on every request."""

    def __init__(self, database, policy, login):
        self.database = database
        self.policy = policy
        self.login = login

    def owner(self, session):
        identity = session.scalar(
            select(Administrator.id).where(Administrator.session_id == self.login)
        )
        if identity is None:
            raise Conflict("Sign in again.")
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
            raise StorageError("Write failed. Reload before retrying.") from None

    def page(self, after=None):
        with self.database.transaction() as session:
            query = select(
                PhotoDraft.id,
                PhotoDraft.revision,
                PhotoDraft.name,
                PhotoDraft.modified_ns,
            ).where(PhotoDraft.owner == self.owner(session))
            if after:
                query = query.where(
                    tuple_(PhotoDraft.modified_ns, PhotoDraft.id)
                    < (after.modified_ns, after.id)
                )
            query = query.order_by(
                PhotoDraft.modified_ns.desc(), PhotoDraft.id.desc()
            ).limit(PAGE_SIZE)
            return tuple(Summary(*row) for row in session.execute(query))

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
                PhotoDraft.owner == self.owner(session),
                func.length(PhotoDraft.payload) <= MAX_BYTES,
            )
        )
        if row is None or revision is not None and row.revision != revision:
            raise Conflict("Draft changed or missing. Check Presentations.")
        summary = Summary(row.id, row.revision, row.name, row.modified_ns)
        return self._snapshot(session, summary, decode(row.name, row.payload))

    def resume(self, identity):
        with self.database.transaction() as session:
            return self.load(session, identity)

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
        with self.writer(cleanup=cleanup, nowait=nowait) as (session, owner, warning):
            original = self.load(session, expected.id, expected.revision)
            content = change(session, original.content)
            summary = Summary(expected.id, new_token(), content.name, time_ns())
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
            return self._snapshot(session, summary, content, warning)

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
