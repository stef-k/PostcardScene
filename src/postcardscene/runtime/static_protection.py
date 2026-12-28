"""Transient static exposure and the existing settings read for playback."""

from sqlalchemy.exc import SQLAlchemyError

from postcardscene.persistence import DatabaseError
from postcardscene.settings import ApplicationSettings, validate_timezone

POLICY_SECONDS = 15.0


def read_static_policy(database):
    with database.transaction(nowait=True) as session:
        row = session.get(ApplicationSettings, 1)
        if row is None:
            raise DatabaseError("Application settings row is missing.")
        duration, timezone = row.maximum_static_dwell_seconds, row.timezone
    if type(duration) is not int or not 300 <= duration <= 14400:
        raise ValueError("Invalid maximum static duration.")
    if type(timezone) is not str:
        raise ValueError("Invalid application timezone.")
    validate_timezone(timezone)
    return duration, timezone


def keys(key):
    if isinstance(key, frozenset):
        return key
    if key is None:
        return frozenset()
    if key[0] == "image":
        return frozenset(("photo", identity) for identity in key[1])
    return frozenset([key])


class StaticExposure:
    """Keep the original age through repeats, outages and unsuccessful probes."""

    def __init__(self, read, clock):
        self.read, self.clock = read, clock
        self.policy = None
        self.policy_at = 0.0
        self.reset()

    def reset(self):
        self.key = None
        self.starts = {}
        self.latched = set()

    @property
    def since(self):
        return min(self.starts.values(), default=None)

    @property
    def expired(self):
        return bool(self.latched)

    def cutoff(self, key):
        self.check()
        shared = keys(key).intersection(self.starts)
        if not shared:
            return None
        if self.latched.intersection(shared) or not self.policy:
            return float("-inf")
        return min(self.starts[k] for k in shared) + self.policy[0]

    def video(self, media, paused, *, seek=False):
        retained = {k for k in self.starts if k[0] != "video"}
        if paused:
            frame = ("video", media)
            if seek:
                self.starts.pop(frame, None)
            retained.add(frame)
        self.ready(frozenset(retained) or None)

    @property
    def deadline(self):
        if self.since is not None and self.policy is not None and not self.expired:
            return self.since + self.policy[0]
        return None

    def refresh(self, *, boundary=False):
        self.check()
        if not boundary and self.clock() < self.policy_at:
            return
        try:
            self.policy = self.read()
        except (DatabaseError, SQLAlchemyError, ValueError):
            pass
        self.policy_at = self.clock() + POLICY_SECONDS
        self.check()

    def check(self):
        if self.policy:
            now = self.clock()
            self.latched.update(
                k for k, t in self.starts.items() if now >= t + self.policy[0]
            )
        return self.expired

    def ready(self, key, *, renew=False, revealed_at=None):
        if renew:
            self.reset()
        now = self.clock() if revealed_at is None else revealed_at
        self.key = key
        self.starts = {k: self.starts.get(k, now) for k in keys(key)}
        self.latched.intersection_update(self.starts)
