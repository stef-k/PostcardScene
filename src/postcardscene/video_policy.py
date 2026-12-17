"""Experimental qualification profiles. No allocation until an admitted read."""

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
        return f"trial3-{self.mib}"

    @property
    def browser(self):
        return dict(
            identity=self.identity, head=self.head, tail=self.tail, ceiling=self.ceiling
        )

    @property
    def admission_bytes(self):
        # Placement is unknown even on forwarded connections. Include a local
        # decoder and fetch/Blob copies in addition to reader and delivery.
        sample = self.head + self.tail
        server = 58 * MIB + 4 * sample
        browser = 128 * MIB + 2 * sample
        return server + browser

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
        VideoPolicy(64, MIB, MIB // 4, 32 * MIB, 2, 2 * MIB),
        VideoPolicy(128, 5 * MIB, MIB, 96 * MIB, 2, 4 * MIB),
        VideoPolicy(256, 8 * MIB, MIB, 256 * MIB, 3, 8 * MIB),
        VideoPolicy(512, 16 * MIB, 2 * MIB, 384 * MIB, 4, 8 * MIB),
    )
}


def resolve(value: int) -> VideoPolicy:
    if type(value) is not int or value not in PROFILES:
        raise ValueError("Invalid video preview budget.")
    return PROFILES[value]
