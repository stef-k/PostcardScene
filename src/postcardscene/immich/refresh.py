"""Stage one authorized cursor traversal for multiple selections in graph order."""

from dataclasses import dataclass, field
from itertools import count
from time import monotonic
from weakref import WeakValueDictionary

from .api import page, search
from .index import Capacity, Cursors, Index, Observations

# Rebuilding a schedule after Sleep must never revive an old grant.
generations = count(1)


@dataclass
class Published:
    index: Index
    generation: int
    completed: float
    expires: float
    # Worker receipt starts expiry, but publication can wait behind a writer.
    published: float = field(default_factory=monotonic)
    # Retain continuity only for live Scene pins, never the whole old index.
    visible: WeakValueDictionary = field(default_factory=WeakValueDictionary)

    def inherit(self, old):
        if old.expires <= self.completed:
            return
        for key, grant in list(old.visible.items()):
            prior = old.index.resolve(grant.asset_id)
            if prior and self.index.resolve(grant.asset_id) == prior:
                self.visible[key] = grant

    @property
    def proof(self):
        # A published index can only shrink until atomic replacement.
        return self.generation, self.index.count


class Membership:
    def __init__(self, pages):
        self.pages = pages
        self.current = {}
        self.pending = {}

    def withdraw(self, asset_id, album=..., *, only=None, started=float("inf")):
        """Remove one asset globally or only in the queried membership scope."""
        for item in self.current.keys() | self.pending.keys():
            if only and item != only:
                continue
            if item.picks:
                picks = dict(item.picks)
                if asset_id not in picks:
                    continue
                scope = picks[asset_id]
            else:
                scope = item.album
            if album is not ... and scope != album:
                continue
            if value := self.current.get(item):
                if value.published > started:
                    continue
                value.index.discard(asset_id)
            if walk := self.pending.get(item):
                if walk.created > started:
                    continue
                walk.staging[item].discard(asset_id)
                if walk.withdrawn is not None:
                    walk.withdrawn.add((item, asset_id))

    def expire(self, now):
        for key, value in list(self.current.items()):
            if now >= value.expires:
                self.current.pop(key).index.close()

    def cancel(self):
        for walk in set(self.pending.values()):
            walk.abort("cancelled")
        for value in self.current.values():
            value.index.close()
        self.current.clear()

    def start(self, selections, account, interval, now):
        groups = {}
        for selection in dict.fromkeys(selections):
            if selection in self.pending:
                continue
            query = (
                selection if selection.picks else (selection.instance, selection.album)
            )
            groups.setdefault(query, []).append(selection)
        return [
            Traversal(self, items, account, interval, now) for items in groups.values()
        ]


class Traversal:
    def __init__(self, owner, items, account, interval, now):
        self.created = self.requested = monotonic()
        self.owner = owner
        self.account = account
        self.interval = interval
        self.deadline = now + 3600
        self.requests = 0
        self.cursor = None
        self.cursors = None
        self.observations = None
        self.failed = {}
        self.staging = {}
        self.withdrawn = None
        self.denied = False
        self.album = items[0].album
        self.picks = items[0].picks
        self.position = 0
        libraries = {item.scope[0] for item in items if item.scope}
        self.library = next(iter(libraries)) if len(libraries) == 1 else ...
        for item in items:
            try:
                self.staging[item] = Index(owner.pages, item)
                owner.pending[item] = self
            except Capacity:
                self.failed[item] = "capacity"

    def abort(self, reason):
        for item, index in self.staging.items():
            index.close()
            self.failed[item] = reason
            self.owner.pending.pop(item)
        self.staging.clear()
        self.release_page_history()

    def release_page_history(self):
        if self.observations:
            self.observations.close()
            self.observations = None
        if self.cursors:
            self.cursors.close()
            self.cursors = None

    def deny_album(self, album, now):
        """Keep independent exact picks in order without retrying the denied album."""
        self.denied = True
        next(iter(self.staging.values())).discard_album(album)
        remaining = self.picks[self.position :]
        self.picks = tuple(pair for pair in remaining if pair[1] != album)
        self.position = 0
        if remaining[0][1] != album:
            return False
        self.cursor = None
        self.release_page_history()
        if not self.picks:
            self.publish(now)
        return True

    def request(self, now):
        if not self.staging:
            raise ValueError("Inactive traversal")
        if now >= self.deadline or self.requests >= 10000:
            self.abort("incomplete")
            raise ValueError("Incomplete traversal")
        # Only a response already in flight can predate a withdrawal.
        self.requested = monotonic()
        self.withdrawn = set()
        self.requests += 1
        return self.query()

    def query(self):
        asset, album = self.picks[self.position] if self.picks else (None, self.album)
        return search(album, asset, self.cursor, library=self.library)

    def accept(self, data, now, peers=()):
        if not self.staging:
            return
        if now >= self.deadline:
            self.abort("incomplete")
            return
        try:
            assets, cursor = page(data)
            self.observe(assets, peers)
            if cursor is not None:
                if self.cursors is None:
                    self.cursors = Cursors(self.owner.pages)
                self.cursors.remember(cursor)
            if cursor is not None or self.observations:
                if not self.observations:
                    self.observations = Observations(self.owner.pages)
                for asset in assets:
                    self.observations.remember(asset)
            self.stage(assets)
            self.withdrawn = None
        except Capacity:
            self.abort("capacity")
            return
        except (ValueError, TypeError, KeyError):
            self.abort("invalid")
            return
        self.cursor = cursor
        if not self.staging:
            self.abort("capacity")
        elif cursor is None:
            self.advance(now, peers)

    def advance(self, now, peers):
        self.release_page_history()
        if self.picks:
            asset_id, album = self.picks[self.position]
            index = next(iter(self.staging.values()))
            if not index.resolve(asset_id):
                for membership in (self.owner, *peers):
                    membership.withdraw(asset_id, album, started=self.requested)
        self.position += 1
        if self.position >= len(self.picks):
            self.publish(now)

    def observe(self, assets, peers):
        expected = self.picks[self.position][0] if self.picks else None
        if expected and any(a.id != expected for a in assets):
            raise ValueError("Wrong asset")
        for asset in assets:
            if not asset.visible:
                for membership in (self.owner, *peers):
                    membership.withdraw(asset.id, started=self.requested)

    def stage(self, assets):
        album = self.picks[self.position][1] if self.picks else self.album
        for item, index in list(self.staging.items()):
            try:
                for asset in assets:
                    if (item, asset.id) not in (self.withdrawn or ()) and item.matches(
                        asset, self.account, album
                    ):
                        index.add(asset)
            except Capacity:
                self.staging.pop(item).close()
                self.owner.pending.pop(item)
                self.failed[item] = "capacity"

    def publish(self, now):
        for item, index in self.staging.items():
            old = self.owner.current.get(item)
            self.owner.current[item] = Published(
                index, next(generations), now, now + 3 * self.interval
            )
            self.owner.pending.pop(item)
            if old:
                self.owner.current[item].inherit(old)
                old.index.close()
        self.staging.clear()
