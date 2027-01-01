"""One display-only scalar or rotating title per placement."""

from itertools import zip_longest

KINDS = ("weather", "headlines", "mapped_value")


def packet(data, item):
    if not item or "error" in item:
        return None
    return dict(
        weather=dict(panel=True, credit=data["credit"], **item),
        fresh=data["fresh"],
        remaining=data["remaining"],
        receipt=data["receipt"],
    )


def first(data, mapping):
    content = data["content"]
    if mapping:
        return packet(data, content["values"].get(mapping))
    return packet(data, next(iter(content["titles"]), None))


class Rotation:
    def __init__(self, positions, scene):
        self.positions = positions
        self.scene = scene
        self.indices = {}
        self.shown = {}
        self.elapsed = 0
        self.running = None

    def transport(self, now, paused):
        if self.running is not None:
            self.elapsed += now - self.running
        self.running = None if paused else now
        ticks, self.elapsed = divmod(self.elapsed, 10)
        for i in self.indices:
            if i in self.shown:
                self.indices[i] += int(ticks)

    def choose(self, i, feeds):
        rows = [
            [(d, t) for t in d["content"]["titles"]] if d and d.get("content") else []
            for d in feeds
        ]
        titles = [pair for group in zip_longest(*rows) for pair in group if pair]
        index = self.indices.setdefault(i, self.positions.get((self.scene, i), 0))
        self.shown.pop(i, None)
        if not titles:
            return None
        self.indices[i] = self.shown[i] = index % len(titles)
        result = packet(*titles[self.indices[i]])
        result["receipt"] += str(self.indices[i])
        return result

    def visible(self, layers):
        for i, index in self.shown.items():
            if layers[i][1] == "ready":
                self.positions[self.scene, i] = index + 1


def track(exposure, layers):
    keys = {(k,) for k, state in layers if k in KINDS and state != "unavailable"}
    if keys.difference(exposure.starts):
        exposure.ready(frozenset(exposure.starts) | keys)
