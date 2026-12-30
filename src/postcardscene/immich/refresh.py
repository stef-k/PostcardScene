"""Stage one authorized cursor traversal for multiple selections in graph order."""

from dataclasses import dataclass

from .api import page, search
from .index import Capacity, Cursors, Index


@dataclass
class Published:
    index: Index
    generation: int
    completed: float
    expires: float


class Membership:
    def __init__(self, pages):
        self.pages = pages
        self.current = {}
        self.pending = {}
        self.generation = 0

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
        self.owner = owner
        self.account = account
        self.interval = interval
        self.deadline = now + 3600
        self.requests = 0
        self.cursor = None
        self.cursors = None
        self.failed = {}
        self.staging = {}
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
        if self.cursors:
            self.cursors.close()
            self.cursors = None

    def request(self, now):
        if not self.staging:
            raise ValueError("Inactive traversal")
        if now >= self.deadline or self.requests >= 10000:
            self.abort("incomplete")
            raise ValueError("Incomplete traversal")
        self.requests += 1
        asset, album = self.picks[self.position] if self.picks else (None, self.album)
        return search(album, asset, self.cursor, library=self.library)

    def accept(self, data, now):
        if not self.staging:
            return
        if now >= self.deadline:
            self.abort("incomplete")
            return
        try:
            assets, cursor = page(data)
            if cursor is not None:
                if self.cursors is None:
                    self.cursors = Cursors(self.owner.pages)
                self.cursors.remember(cursor)
            self.stage(assets)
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
            if self.cursors:
                self.cursors.close()
                self.cursors = None
            self.position += 1
            if self.position >= len(self.picks):
                self.publish(now)

    def stage(self, assets):
        expected, album = (
            self.picks[self.position] if self.picks else (None, self.album)
        )
        if expected and any(a.id != expected for a in assets):
            raise ValueError("Wrong asset")
        for item, index in list(self.staging.items()):
            try:
                for asset in assets:
                    if item.matches(asset, self.account, album):
                        index.add(asset)
            except Capacity:
                self.staging.pop(item).close()
                self.owner.pending.pop(item)
                self.failed[item] = "capacity"

    def publish(self, now):
        for item, index in self.staging.items():
            old = self.owner.current.get(item)
            self.owner.generation += 1
            self.owner.current[item] = Published(
                index, self.owner.generation, now, now + 3 * self.interval
            )
            self.owner.pending.pop(item)
            if old:
                old.index.close()
        self.staging.clear()
