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


class StaticExposure:
    """Keep the original age through repeats, outages and unsuccessful probes."""

    def __init__(self, read, clock):
        self.read, self.clock = read, clock
        self.policy = None
        self.policy_at = 0.0
        self.reset()

    def reset(self):
        self.key = None
        self.since = None
        self.expired = False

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
        deadline = self.deadline
        if deadline is not None and self.clock() >= deadline:
            self.expired = True
        return self.expired

    def ready(self, key, *, renew=False):
        if key is None:
            self.reset()
        elif renew or key != self.key:
            self.key = key
            self.since = self.clock()
            self.expired = False
