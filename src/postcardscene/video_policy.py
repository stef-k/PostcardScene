"""Experimental qualification profiles. No allocation until an admitted read."""

from collections import Counter
from dataclasses import dataclass

MIB = 1 << 20
PACKET = 65536
DEFAULT = 128


@dataclass(frozen=True)
class VideoPolicy:
    mib: int
    head: int
    tail: int
    ceiling: int
    spacing: int
    socket_limit: int

    @property
    def identity(self):
        return f"trial6-{self.mib}"

    @property
    def browser(self):
        if not self.head:
            return None
        return dict(
            identity=self.identity, head=self.head, tail=self.tail, ceiling=self.ceiling
        )

    def demands(self, https):
        """Additional web, reader and proxy bytes, including socket overshoot."""
        sample = self.head + self.tail
        return 8 * MIB + sample, 64 * MIB + sample, 12 * MIB if https else 0

    def admits(self, additional, sockets, residual):
        # Always carry the largest predecessor's shared-owner allowance.
        # Neither wrapper disposal nor empty sockets prove allocator retirement.
        retained = 28 * MIB
        return (
            0 <= sockets < self.socket_limit
            and additional + retained + sockets + residual <= self.mib * MIB
        )

    def windows(self, format, size):
        if type(size) is not int or not 0 < size <= self.ceiling:
            raise ValueError
        if format == "webm":
            return ((0, min(size, self.head)),)
        if format != "mp4":
            raise ValueError
        if size <= self.head + self.tail:
            return ((0, size),)
        return ((0, self.head), (size - self.tail, self.tail))

    def packets(self, format, size):
        for offset, length in self.windows(format, size):
            for start in range(0, length, PACKET):
                yield offset + start, min(PACKET, length - start)


PROFILES = {
    p.mib: p
    for p in (
        # Keep saved trial choices readable without silently increasing consent.
        VideoPolicy(64, 0, 0, 0, 0, 0),
        VideoPolicy(128, 5 * MIB, MIB, 96 * MIB, 2, 4 * MIB),
        VideoPolicy(256, 8 * MIB, MIB, 256 * MIB, 3, 8 * MIB),
        VideoPolicy(512, 16 * MIB, 2 * MIB, 384 * MIB, 4, 8 * MIB),
    )
}


def resolve(value: int) -> VideoPolicy:
    if type(value) is not int or value not in PROFILES:
        raise ValueError("Invalid video preview budget.")
    return PROFILES[value]


def residual_charges(stats) -> Counter[str]:
    """Charge kernel and potentially non-reclaimable file pages in each owner."""

    def count(name):
        value = int(stats[name])
        if value < 0:
            raise ValueError
        return value

    # Only ordinary file LRU pages may qualify. Counters can overlap or lag.
    outside_lru = count("file") - count("active_file") - count("inactive_file")
    # Shmem is file-backed but on the anonymous LRU. A lock may also
    # cover anonymous pages, so keep unevictable as a separate bound.
    return Counter(
        sock=count("sock"),
        kernel=count("kernel"),
        dirty=count("file_dirty"),
        writeback=count("file_writeback"),
        off_list=max(outside_lru, count("shmem")),
        locked=count("unevictable"),
    )
