"""Runtime-only ordered indexes. One writer owns staging and publication."""

import sqlite3
from hashlib import sha256
from uuid import UUID


class Capacity(ValueError):
    """The shared page budget or a selection limit was reached."""


class Pages:
    def __init__(self, limit=32 * 1024 * 1024):
        self.free = limit // 4096


class Store:
    """Charge SQLite pages before allocation, including B-tree splits."""

    def __init__(self, pages, schema):
        self.pages = pages
        self.used = 0
        self.db = sqlite3.connect(
            ":memory:", isolation_level=None, check_same_thread=False
        )
        self.db.execute("pragma page_size=4096")
        self.db.execute("pragma temp_store=memory")
        try:
            self.write(schema, ())
        except BaseException:
            self.close()
            raise

    def write(self, sql, params):
        maximum = self.used + self.pages.free
        if not maximum:
            raise Capacity
        self.db.execute(f"pragma max_page_count={maximum}")
        try:
            self.db.execute(sql, params)
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_FULL:
                raise Capacity from None
            raise
        finally:
            used = self.db.execute("pragma page_count").fetchone()[0]
            self.pages.free -= used - self.used
            self.used = used

    def close(self):
        self.db.close()
        self.pages.free += self.used
        self.used = 0


class Cursors(Store):
    def __init__(self, pages):
        super().__init__(
            pages, "create table seen(cursor blob primary key) without rowid"
        )

    def remember(self, cursor):
        try:
            self.write("insert into seen values(?)", (cursor.encode(),))
        except sqlite3.IntegrityError:
            raise ValueError("Repeated cursor") from None


class Observations(Store):
    """Charge one normalized metadata fingerprint per ID, including nonmatches."""

    def __init__(self, pages):
        super().__init__(
            pages, "create table seen(id blob primary key, digest blob) without rowid"
        )

    def remember(self, asset):
        key = UUID(asset.id).bytes
        digest = sha256(repr(asset).encode()).digest()
        old = self.db.execute("select digest from seen where id=?", (key,)).fetchone()
        if old is None:
            self.write("insert into seen values(?,?)", (key, digest))
        elif old[0] != digest:
            raise ValueError("Conflicting asset")


class Index(Store):
    def __init__(self, pages, selection):
        super().__init__(
            pages,
            "create table members(k blob primary key,w integer,h integer) without rowid",
        )
        self.selection = selection
        self.count = 0

    def key(self, asset_id):
        raw = UUID(asset_id).bytes
        if not self.selection.picks:
            return raw
        for position, (value, _) in enumerate(self.selection.picks):
            if value == asset_id:
                return position.to_bytes(2, "big") + raw
        raise ValueError("Unknown pick")

    def add(self, asset):
        key = self.key(asset.id)
        size = (asset.width, asset.height)
        old = self.db.execute("select w,h from members where k=?", (key,)).fetchone()
        if old:
            if old != size:
                raise ValueError("Conflicting dimensions")
            return
        if self.count >= 100000:
            raise Capacity
        self.write("insert into members values(?,?,?)", (key, *size))
        self.count += 1

    def choose(self, *, after=None, wrap=True, recent=(), fraction=None):
        if not self.count:
            return None
        if fraction is None:
            row = self.db.execute(
                "select * from members where k>? order by k limit 1",
                (self.key(after) if after else b"",),
            ).fetchone()
            if not row and wrap:
                row = self.db.execute(
                    "select * from members order by k limit 1"
                ).fetchone()
        else:
            if not 0 <= fraction < 1 or len(recent) > 32:
                raise ValueError("Invalid shuffle")
            keys = dict.fromkeys(self.key(a) for a in reversed(recent))
            excluded = [
                k
                for k in keys
                if self.db.execute("select 1 from members where k=?", (k,)).fetchone()
            ][: self.count - 1]
            rank = int(fraction * (self.count - len(excluded)))
            slots = ",".join("?" for _ in excluded)
            row = self.db.execute(
                f"select * from members where k not in ({slots}) order by k limit 1 offset ?",
                (*excluded, rank),
            ).fetchone()
        if row:
            return str(UUID(bytes=row[0][-16:])), row[1], row[2]
        return None

    def discard_album(self, album):
        for asset_id, scope in self.selection.picks:
            if scope == album:
                self.discard(asset_id)

    def discard(self, asset_id):
        removed = self.db.execute(
            "delete from members where k=?", (self.key(asset_id),)
        ).rowcount
        self.count -= removed

    def missing_picks(self):
        """One flag per ordered pick, bounded to fit beside a sample chunk."""
        picks = self.selection.picks
        if not picks or self.count == len(picks):
            return ""
        present = {key[2:] for (key,) in self.db.execute("select k from members")}
        return "".join(
            "0" if UUID(asset).bytes in present else "1" for asset, _ in picks
        )

    def resolve(self, asset_id):
        row = self.db.execute(
            "select w,h from members where k=?", (self.key(asset_id),)
        ).fetchone()
        if row:
            return (asset_id, *row)
        return None
