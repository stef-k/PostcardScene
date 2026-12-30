"""Ordered Scene admission and the lifetime of pinned upstream stills."""

import multiprocessing
from dataclasses import replace
from time import monotonic, time

from postcardscene.mounted_source import _cleanup_worker

from .delivery import Grant, Movie, PhotoRoute, prepare
from .schedule import SOURCE_FAILURES, Schedule, withdraw_source


def pin(owner, widget, identity):
    if not owner or not owner.lock.acquire(timeout=0.05):
        return None
    try:
        item = owner.widgets.get(widget)
        epoch = owner.epoch()
        if not item or epoch is None or item.instance != identity[0]:
            return None
        entry = owner.entries.get(item.instance)
        if not isinstance(entry, Schedule):
            return None
        value = entry.membership.current.get(item)
        if (
            not value
            or value.expires <= monotonic()
            or not value.index.resolve(identity[1])
        ):
            return None
        return Grant(
            entry.saved, item, identity[1], value.generation, value.expires, epoch
        )
    finally:
        owner.lock.release()


def withdraw(owner, grant, reason):
    if not owner:
        return
    album = dict(grant.item.picks).get(grant.asset_id, grant.item.album)
    with owner.lock:
        if current(owner, grant, True):
            observe(
                owner,
                grant.saved,
                reason,
                grant.asset_id,
                album,
                grant.item,
                started=grant.started,
            )


def observe(
    owner,
    saved,
    reason,
    asset_id=None,
    album=None,
    item=None,
    *,
    query_id=None,
    started,
):
    """Apply a current worker observation under the runtime connection lock."""
    if reason in SOURCE_FAILURES:
        withdraw_source(
            owner,
            saved,
            dict(reason=reason),
            monotonic(),
            time(),
            interactive=item is None,
        )
        return
    for key, entry in owner.schedules(saved.instance, saved):
        if query_id:
            item = next((s for s in entry.items if s.query_id == query_id), None)
        if reason == "query":
            entry.deny(item, album, reason, monotonic(), time(), started)
            if not entry.current and key in owner.jobs:
                owner.jobs[key].cancel.set()
        elif asset_id and reason == "scope" and item:
            entry.membership.withdraw(asset_id, only=item, started=started)
        elif asset_id and reason in ("membership", "missing", "changed"):
            entry.membership.withdraw(
                asset_id, album if reason == "membership" else ..., started=started
            )


def publish_observations(owner, job):
    """Consume private preview and discovery metadata before returning the result."""
    result = job.result
    state = owner.test.get("discovery")
    asset, album = result.pop("exact", (None, state.query["album"] if state else None))
    started = job.started
    for event in result.pop("losses", ()):
        observe(owner, job.saved, *event, started=started)
    observe(
        owner,
        job.saved,
        result["reason"],
        asset,
        album,
        query_id=result.pop("query_id", None),
        started=started,
    )
    for key in result.pop("withdrawn", ()):
        observe(owner, job.saved, "missing", key, started=started)


def current(owner, grant, include_review):
    if owner.epoch() != grant.epoch:
        return False
    for key, entry in owner.schedules(grant.item.instance, grant.saved):
        if key.startswith("@") and (
            not include_review or not owner.review.accepts(grant.epoch)
        ):
            continue
        value = entry.membership.current.get(grant.item)
        if value and value.generation == grant.generation:
            return (
                value.expires > monotonic()
                and value.index.resolve(grant.asset_id) is not None
            )
    return False


def authorized(owner, grant, *, include_review=False):
    if not owner.lock.acquire(timeout=0.05):
        return False
    try:
        return current(owner, grant, include_review)
    finally:
        owner.lock.release()


class Transfer:
    def __init__(self, grant, end, verify=False, capacity=32 << 20):
        self.grant = replace(grant, started=monotonic())
        self.end = end
        ctx = multiprocessing.get_context("spawn")
        self.pipe, peer = ctx.Pipe()
        with peer:
            self.process = ctx.Process(
                target=prepare, args=(peer, grant, end, verify, capacity)
            )
            self.process.start()

    def result(self, deadline, owner=None):
        try:
            while monotonic() < self.end:
                if not self.pipe.poll(min(deadline.check(), self.end - monotonic())):
                    if owner and not authorized(owner, self.grant, include_review=True):
                        break
                    continue
                result = self.pipe.recv()
                deadline.check()
                if monotonic() >= self.end:
                    break
                if isinstance(result, str):
                    withdraw(owner, self.grant, result)
                    break
                if owner and not authorized(owner, self.grant, include_review=True):
                    break
                return result
        except (EOFError, OSError):
            pass
        return None

    def close(self):
        self.pipe.close()
        _cleanup_worker(self.process)


class Admission:
    def __init__(self, owner, deadline):
        self.owner = owner
        self.deadline = deadline
        self.start = monotonic()
        self.pending = []
        self.renewals = {}
        self.movie = None
        self.movie_observed = False
        self.probe = None
        self.pins = {}
        self.remaining = 24000000
        self.slots = [32 << 20, 32 << 20]

    def close(self):
        if self.probe:
            self.probe[2].close()
            self.movie.receiver.close()
            self.probe = None
        while self.pending:
            self.pending.pop().close()

    def launch(self, grant, end, capacity=32 << 20):
        job = Transfer(grant, end, capacity=capacity)
        self.pending.append(job)
        return job

    def apply(self, target, delivery):
        for i, layer in enumerate(target.layers):
            choice = target.remote.get(i)
            if not choice:
                self.local(layer, target, delivery)
                continue
            grants = [
                pin(self.owner, choice.widget_id, identity) for identity in choice.media
            ]
            if not all(grants):
                layer["enabled"] = False
                continue
            if choice.kind == "video":
                grant = grants[0]
                job = self.launch(grant, self.deadline.end - 2)
                ctx = multiprocessing.get_context("spawn")
                receiver, sender = ctx.Pipe()
                self.probe = i, job, sender
                lease = ctx.RawValue("d", min(grant.expires, self.start + 60))
                self.movie = target.video = Movie(grant, receiver, lease)
                layer["remote"] = True
            elif choice.kind == "photo_strip":
                for grant in grants:
                    self.photos(i, layer, [grant], target)
            else:
                self.photos(i, layer, grants, target)
            if i in self.pins:
                layer["remote"] = True

    def admit_local(self, kind, sizes, delivery):
        """Return the admitted cell positions in paint order, reserving pairs together."""
        accepted = []
        remaining = self.remaining
        for i, (path, size, w, h) in enumerate(sizes):
            cost = w * h
            if size > 32 << 20 or cost > remaining:
                continue
            if delivery.header_ready(path, self.deadline, self.start + 3):
                remaining -= cost
                accepted.append(i)
        if kind == "portrait_image_pair" and len(accepted) != len(sizes):
            return []
        self.remaining = remaining
        return accepted

    def local(self, layer, target, delivery):
        assets = layer["assets"]
        admitted = self.admit_local(
            layer["kind"],
            [(a["path"], 0, a["width"], a["height"]) for a in assets],
            delivery,
        )
        for i, a in enumerate(list(assets)):
            if i not in admitted:
                assets.remove(a)
                target.assets.pop(a["path"])

    def finish_probe(self):
        """Only the movie route waits for this result during local decode."""
        if not self.probe:
            return
        i, job, sender = self.probe
        result = job.result(self.deadline, self.owner)
        self.deadline.check()
        if (
            result
            and self.valid(self.movie.grant)
            and monotonic() < self.deadline.end - 2
        ):
            self.pins[i] = [(self.movie.grant, result[0])]
            sender.send(result)
        else:
            self.movie.lease.value = 0
            sender.send(None)

    def receive(self, grants):
        end = self.start + 3
        if monotonic() >= end or not grants:
            return []
        # Each transfer can use only the uncommitted suffix of its slot.
        # Small strip cells can share a slot without growing the Scene budget.
        self.slots.sort(reverse=True)
        jobs = [self.launch(g, end, self.slots[j]) for j, g in enumerate(grants)]
        results = [job.result(self.deadline, self.owner) for job in jobs]
        if all(results) and self.reserve(results):
            return list(zip(jobs, results, strict=True))
        for job in jobs:
            self.pending.remove(job)
            job.close()
        return []

    def reserve(self, results):
        if len(results) == 2 and any(w >= h for _, w, h, _, _, _ in results):
            return False
        cost = sum(w * h for _, w, h, _, _, _ in results)
        if cost > self.remaining:
            return False
        self.remaining -= cost
        for j, result in enumerate(results):
            self.slots[j] -= result[-1]
        return True

    def photos(self, i, layer, grants, target):
        for job, (asset, w, h, mime, rendition, length) in self.receive(grants):
            path = f"remote/{i}/{len(layer['assets'])}"
            target.assets[path] = (
                PhotoRoute(job.grant.identity, mime, length, w, h),
                job.pipe,
            )
            layer["assets"].append(
                dict(path=path, width=w, height=h, rendition=rendition)
            )
            self.pins.setdefault(i, []).append((job.grant, asset))

    def valid(self, grant):
        return authorized(self.owner, grant)

    def recheck(self, deadline, detached=False):
        # Leave time for Chromium to remove failed placements and publish survivors.
        end = deadline.end - 2
        self.check_movie()
        self.leases = {}
        self.next_check = {i: self.start + 30 for i in self.pins}
        for i, group in self.pins.items():
            self.leases[i] = 0
            if group[0][1].kind == "VIDEO" and (detached or not self.movie.lease.value):
                continue
            for grant, asset in group:
                deadline.check()
                if monotonic() >= end or not self.valid(grant):
                    break
                job = Transfer(grant, end, True)
                try:
                    if job.result(deadline, self.owner) != asset:
                        break
                finally:
                    job.close()
            else:
                self.leases[i] = min(
                    self.start + 60, *(grant.expires for grant, _ in group)
                )

    def check_movie(self):
        # Delivery writes one terminal outcome. Renewal may already have
        # stopped playback, and a stale observation must never be retried.
        if self.movie and not self.movie_observed and self.movie.reason:
            self.movie_observed = True
            self.movie.lease.value = 0
            withdraw(self.owner, self.movie.failed_grant, self.movie.reason)

    def can_reveal(self):
        """Fence local withdrawal between the remote check and Chromium reveal."""
        self.check_movie()
        return all(
            (asset.kind != "VIDEO" or self.movie.expires > monotonic())
            and self.leases[i] > monotonic()
            and self.valid(grant)
            for i, group in self.pins.items()
            if self.leases[i]
            for grant, asset in group
        )

    def follow_refresh(self, i, group, now):
        """Carry a live lease across continuous membership, never across loss."""
        if not self.owner.lock.acquire(timeout=0.05):
            return False
        try:
            for pos, (grant, asset) in enumerate(group):
                entry = self.owner.entries.get(grant.item.instance)
                if (
                    self.owner.epoch() != grant.epoch
                    or not isinstance(entry, Schedule)
                    or entry.saved != grant.saved
                ):
                    return False
                value = entry.membership.current.get(grant.item)
                if (
                    not value
                    or value.expires <= now
                    or not value.index.resolve(asset.id)
                ):
                    return False
                if value.generation != grant.generation:
                    if value.visible.get(id(grant)) is not grant:
                        return False
                    grant = replace(
                        grant, generation=value.generation, expires=value.expires
                    )
                    group[pos] = grant, asset
                    if asset.kind == "VIDEO":
                        self.movie.generation.value = grant.generation
                    self.next_check[i] = now
                value.visible[id(grant)] = grant
            return True
        finally:
            self.owner.lock.release()

    def update(self, browser, url, cancelled):
        if not self.pins:
            return
        self.check_movie()
        now = monotonic()
        packets = {}
        for i, group in self.pins.items():
            if self.leases[i] > now and not self.follow_refresh(i, group, now):
                self.leases[i] = 0
            if self.leases[i] <= now:
                self.cancel(i)
            elif now >= self.next_check[i]:
                self.renew(i, group, now)
            if group[0][1].kind == "VIDEO" and self.movie:
                if self.movie.lease.value:
                    self.movie.lease.value = self.leases[i]
                self.check_movie()
                if not self.movie.lease.value:
                    self.cancel(i)
            packets[i] = max(0, self.leases[i] - now)
        browser.weather(url, {"leases": packets}, now, cancelled=cancelled)

    def cancel(self, i):
        renewal = self.renewals.pop(i, None)
        if renewal:
            renewal[2].close()
        self.leases[i] = 0

    def retire(self):
        try:
            for i in list(self.renewals):
                self.cancel(i)
        finally:
            if self.movie:
                self.movie.lease.value = 0
                self.check_movie()

    def renew(self, i, group, now):
        if i not in self.renewals:
            if self.renewals:
                return
            self.renewals[i] = (
                now,
                0,
                Transfer(group[0][0], min(now + 10, self.leases[i]), True),
            )
            return
        start, pos, job = self.renewals[i]
        if not job.pipe.poll() and now < job.end:
            return
        try:
            result = job.pipe.recv() if monotonic() < job.end else None
            if monotonic() >= job.end:
                result = None
        except (EOFError, OSError):
            result = None
        finally:
            job.close()
            del self.renewals[i]
        grant, expected = group[pos]
        self.next_check[i] = start + 30
        if result != expected:
            if isinstance(result, str):
                withdraw(self.owner, job.grant, result)
            if expected.kind == "VIDEO" or result not in (None, "server", "limit"):
                self.leases[i] = 0
            return
        # A failed check still retires its live use. A stale success cannot
        # extend the lease or authorize the rest of the replacement group.
        if grant.generation != job.grant.generation:
            self.next_check[i] = now
            return
        if pos + 1 < len(group):
            self.next_check[i] = now
            self.renewals[i] = (
                start,
                pos + 1,
                Transfer(group[pos + 1][0], min(now + 10, self.leases[i]), True),
            )
        else:
            self.leases[i] = min(start + 60, grant.expires)
