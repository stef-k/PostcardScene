"""Fair turns for current Immich selections in the saved connection slots."""

import json
from collections import deque
from dataclasses import dataclass
from time import monotonic

from sqlalchemy import select

from postcardscene import domain as d
from postcardscene.connections.cache import Entry
from postcardscene.settings import read_playback_settings

from .refresh import Membership
from .selection import widget_selection

SOURCE_FAILURES = (
    "auth",
    "account",
    "version",
    "permissions",
    "destination",
    "tls",
    "credential",
    "approval",
    "review",
)


def graph(session, identity=None):
    if identity is None:
        identity = read_playback_settings(session).active_sequence_id
    if not identity:
        return {}
    result = {}
    query = (
        select(d.Widget, d.Source)
        .join(d.Source, d.Widget.source_id == d.Source.id)
        .join(d.ScenePlacement, d.ScenePlacement.widget_id == d.Widget.id)
        .join(d.Scene, d.Scene.id == d.ScenePlacement.scene_id)
        .join(d.SequenceMembership, d.SequenceMembership.scene_id == d.Scene.id)
        .where(
            d.SequenceMembership.sequence_id == identity,
            d.Source.kind == "immich",
            d.Scene.execution == "rich",
            d.Widget.enabled,
            d.Scene.enabled,
            d.Source.enabled,
        )
        .order_by(d.SequenceMembership.position, d.ScenePlacement.position)
        .limit(65)
    )
    for widget, source in session.execute(query):
        item = widget_selection(widget.configuration, widget.kind, source.instance)
        result[widget.id] = item
    return result


@dataclass(frozen=True)
class Candidate:
    identity: tuple
    display_width: int
    display_height: int

    @property
    def orientation(self):
        return "portrait" if self.display_height > self.display_width else "landscape"


class Schedule:
    def __init__(self, saved, items, pages, now):
        self.created = monotonic()
        self.saved = saved
        self.items = items
        self.membership = Membership(pages)
        self.timers = {item: Entry(saved, now) for item in items}
        self.queue = deque()
        self.current = None
        self.embargo = 0
        self.started = None

    @property
    def due(self):
        due = min((t.due for t in self.timers.values()), default=float("inf"))
        if self.queue:
            due = min(due, self.queue[0][0])
        return max(self.embargo, due)

    def status(self, now):
        self.membership.expire(now)
        states = []
        for item, timer in self.timers.items():
            value = self.membership.current.get(item)
            walk = self.membership.pending.get(item)
            due = max(self.embargo, timer.due)
            states.append(
                dict(
                    reason=timer.reason,
                    requests=walk.requests if walk else None,
                    last=int(timer.succeeded) if timer.succeeded else None,
                    retry=max(0, int(due - now)) if due < float("inf") else None,
                    stale=bool(
                        value
                        and (
                            timer.reason != "ok"
                            or now >= value.completed + timer.interval
                        )
                    ),
                    missing=len(item.picks) - value.index.count
                    if value and item.picks
                    else 0,
                    matches=value.index.count if value else None,
                )
            )
        return dict(selections=states)

    def retry(self, now):
        for timer in self.timers.values():
            if timer.started is not None and now < max(
                timer.started + 60, self.embargo
            ):
                from postcardscene.connections.records import Fault

                raise Fault("wait")
        for timer in self.timers.values():
            timer.retry(now)

    def failures_present(self):
        return any(t.reason not in ("pending", "ok") for t in self.timers.values())

    def discard(self):
        self.membership.cancel()
        self.queue.clear()
        self.current = None

    def enqueue(self, now):
        due = [item for item, t in self.timers.items() if t.due <= now]
        for item in due:
            self.timers[item].started = now
            self.timers[item].due = float("inf")
        for walk in self.membership.start(
            due, self.saved.config["account"], self.saved.config["minutes"] * 60, now
        ):
            if walk.staging:
                self.queue.append((now, walk))
            self.failures(walk, now, 0)

    def turn(self, now):
        if now < self.embargo:
            return None
        self.enqueue(now)
        if not self.queue:
            return None
        _, walk = self.queue.popleft()
        self.current = walk
        if not walk.requests:
            walk.requests = 3
            return self.saved.config | dict(browse=False)
        try:
            payload = json.loads(walk.request(now))
        except ValueError:
            self.failures(walk, now, 0)
            self.current = None
            return None
        return self.saved.config | dict(continuation=payload)

    def join(self, config, now):
        """Reserve only identical due requests. The peer owns its own traversal."""
        self.enqueue(now)
        if not self.queue:
            return None
        walk = self.queue[0][1]
        if walk.requests:
            if (
                "continuation" not in config
                or json.loads(walk.query()) != config["continuation"]
            ):
                return None
        elif "browse" not in config:
            return None
        # Leave it queued in case the initiating graph is cancelled.
        walk.withdrawn = set()
        return walk, walk.query(), monotonic()

    def consume(self, reservation, now):
        walk, query, requested = reservation
        if not self.queue or self.queue[0][1] is not walk or walk.query() != query:
            return False
        losses = walk.withdrawn
        if not self.turn(now):
            return False
        walk.requested = requested
        walk.withdrawn = losses
        return True

    def failures(self, walk, now, utc):
        for item, reason in walk.failed.items():
            if not walk.denied:
                self.timers[item].complete(dict(reason=reason), now, utc)
        walk.failed.clear()

    def deny(self, item, album, reason, now, utc, started):
        if self.created > started:
            return
        for selection, timer in self.timers.items():
            if selection != item and not (
                album
                and (
                    selection.album == album
                    or any(a == album for _, a in selection.picks)
                )
            ):
                continue
            prior = self.membership.current.get(selection)
            if prior and prior.published > started:
                continue
            pending = self.membership.pending.get(selection)
            if pending and pending.created > started:
                if not prior:
                    continue
                pending = None
            if album and selection.picks:
                if prior:
                    prior.index.discard_album(album)
                if (
                    pending
                    and pending.deny_album(album, now)
                    and pending is self.current
                ):
                    self.current = None
                    if pending.staging:
                        self.queue.append((now, pending))
            else:
                if prior:
                    self.membership.current.pop(selection).index.close()
                if pending:
                    if len(pending.staging) == 1:
                        pending.abort(reason)
                        self.failures(pending, now, utc)
                    else:
                        pending.staging.pop(selection).close()
                        self.membership.pending.pop(selection)
            timer.complete(dict(reason=reason), now, utc)
        self.queue = deque((t, w) for t, w in self.queue if w.staging)
        if self.current and not self.current.staging:
            self.current = None

    def complete(self, result, now, utc, peers=()):
        reason = result["reason"]
        walk, self.current = self.current, None
        if reason in SOURCE_FAILURES:
            self.discard()
            for timer in self.timers.values():
                timer.complete(result, now, utc)
            return
        if not walk:
            return
        before = tuple(walk.staging)
        if reason != "ok":
            self.embargo = max(self.embargo, now + result.get("delay", 0))
            if reason in ("query", "missing"):
                album = walk.picks[walk.position][1] if walk.picks else walk.album
                for item in before:
                    for entry in (self, *peers):
                        entry.deny(item, album, reason, now, utc, walk.requested)
            else:
                walk.abort(reason)
        elif "assets" in result:
            walk.accept(result, now, [entry.membership for entry in peers])
        if walk.staging:
            self.queue.append((now, walk))
        else:
            for item in before:
                if reason == "ok" and not walk.denied and item not in walk.failed:
                    self.timers[item].complete(dict(reason="ok", iid=None), now, utc)
        self.failures(walk, now, utc)

    def choose(self, item, now, **options):
        self.membership.expire(now)
        value = self.membership.current.get(item)
        if not value:
            return None
        row = value.index.choose(**options)
        if row:
            return Candidate((item.instance, row[0]), row[1], row[2])
        return None


def withdraw_source(runtime, saved, result, now, utc, *, interactive=False):
    """Definitive failures invalidate the saved revision across all selections."""
    if runtime.browse and runtime.browse.saved == saved:
        runtime.browse = None
    if not interactive and runtime.test and runtime.test.get("saved") == saved:
        runtime.cancel_test()
    for name, affected in runtime.schedules(saved.instance, saved):
        affected.complete(result, now, utc)
        if job := runtime.jobs.get(name):
            job.cancel.set()
        if name.startswith("@"):
            runtime.review.failed_position = runtime.review.positions.get(
                affected.items[0]
            )
            runtime.review.failure = result["reason"]
            runtime.review.state = "unavailable"
            runtime.review.pins.clear()


def finish_turn(runtime, key, entry, result, now, utc):
    """Apply Source-wide observations even when only one graph was due."""
    instance = key.removeprefix("@")
    if delay := result.get("delay"):
        end = runtime.embargoes[instance] = max(
            runtime.embargoes.get(instance, 0), now + delay
        )
        for _, affected in runtime.schedules(instance, entry.saved):
            affected.embargo = end
    if result["reason"] in SOURCE_FAILURES:
        withdraw_source(runtime, entry.saved, result, now, utc)
        return
    peers = {
        name: other
        for name, other in runtime.schedules(instance, entry.saved)
        if other is not entry
    }
    entry.complete(result, now, utc, peers.values())
    for name, other in peers.items():
        if other.current is None and name in runtime.jobs:
            runtime.jobs[name].cancel.set()


def candidate(
    runtime, widget, *, after=None, recent=(), fraction=None, wrap=True, exact=None
):
    """Return NotImplemented for local Widgets so their catalog path stays independent."""
    item = runtime.widgets.get(widget)
    if not item:
        return NotImplemented
    if not runtime.lock.acquire(False):
        return None
    try:
        import time

        schedule = runtime.entries.get(item.instance)
        if (
            runtime.epoch() is None
            or not isinstance(schedule, Schedule)
            or runtime.widgets.get(widget) != item
        ):
            return None
        now = time.monotonic()
        if exact:
            value = schedule.membership.current.get(item)
            if value and value.expires > now and exact[0] == item.instance:
                row = value.index.resolve(exact[1])
                if row:
                    return Candidate(exact, row[1], row[2])
            return None
        return schedule.choose(
            item,
            now,
            after=after[1] if after and after[0] == item.instance else None,
            recent=[k for source, k in recent if source == item.instance],
            fraction=fraction,
            wrap=wrap,
        )
    finally:
        runtime.lock.release()
