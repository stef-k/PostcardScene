"""Durable weekly operating windows and pure current-instant operating policy."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import floor
from typing import Literal
from zoneinfo import ZoneInfo

from sqlalchemy import CheckConstraint, delete, select, text, update
from sqlalchemy.orm import Mapped, mapped_column

from postcardscene.persistence import Base, Database, DatabaseError
from postcardscene.settings import ApplicationSettings, validate_timezone

MAX_WINDOWS = 64
MAX_OVERRIDE_MINUTES = 10080


MODES = ("presentation", "screensaver", "sleep")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MAX_COUNTER = 2**63 - 1


def check_revision(actual, expected):
    if expected is not None and actual != expected:
        raise ValueError("Saved settings changed. Reload before trying again.")


def increment(value):
    if value == MAX_COUNTER:
        raise ValueError("Schedule revision exhausted. Seek service recovery.")
    return value + 1


class OperatingWindow(Base):
    __tablename__ = "operating_window"
    __table_args__ = (
        CheckConstraint(
            "typeof(weekday) = 'integer' AND weekday BETWEEN 0 AND 6",
            name="weekday_range",
        ),
        CheckConstraint(
            "typeof(start_minute) = 'integer' AND start_minute BETWEEN 0 AND 1439",
            name="start_range",
        ),
        CheckConstraint(
            "typeof(end_minute) = 'integer' AND end_minute BETWEEN 1 AND 1440",
            name="end_range",
        ),
        CheckConstraint("start_minute != end_minute", name="distinct_minutes"),
        CheckConstraint(
            "mode IN ('presentation','screensaver','sleep')", name="window_mode"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    weekday: Mapped[int]
    start_minute: Mapped[int]
    end_minute: Mapped[int]
    mode: Mapped[str] = mapped_column(server_default="presentation")


@dataclass(frozen=True)
class WeeklyWindow:
    weekday: int
    start_minute: int
    end_minute: int
    mode: str = "presentation"

    def __post_init__(self):
        for value, low, high in (
            (self.weekday, 0, 6),
            (self.start_minute, 0, 1439),
            (self.end_minute, 1, 1440),
        ):
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Window weekday/minutes must be integers in range.")
        if self.start_minute == self.end_minute or self.mode not in MODES:
            raise ValueError("Choose different times and a valid mode.")

    def pieces(self):
        if self.end_minute < self.start_minute:
            yield self.weekday, self.start_minute, 1440
            yield (self.weekday + 1) % 7, 0, self.end_minute
        else:
            yield self.weekday, self.start_minute, self.end_minute


def conflicts(windows):
    by_day = [[] for _ in DAYS]
    for index, window in enumerate(windows, 1):
        for day, start, end in window.pieces():
            for previous, mode, left, right in by_day[day]:
                low, high = max(start, left), min(end, right)
                if mode != window.mode and low < high:
                    yield (
                        previous,
                        index,
                        f"{DAYS[day]} {low // 60:02}:{low % 60:02}–{high // 60:02}:{high % 60:02}",
                    )
            by_day[day].append((index, window.mode, start, end))


def _validate_windows(enabled, windows):
    if type(enabled) is not bool:
        raise ValueError("Schedule enabled must be bool.")
    if type(windows) is not tuple or len(windows) > MAX_WINDOWS:
        raise ValueError("Supply a tuple of at most 64 weekly windows.")
    if any(type(window) is not WeeklyWindow for window in windows):
        raise ValueError("Supply WeeklyWindow records.")
    for first, second, when in conflicts(windows):
        raise ValueError(f"Windows {first} and {second} conflict on {when}.")


def _validate_override(active, until):
    if active is None and until is None:
        return
    if active not in MODES or type(until) is not int or not 0 <= until <= 2**63 - 1:
        raise ValueError("Override requires a mode and nonnegative UTC Unix seconds.")


@dataclass(frozen=True)
class OperatingSchedule:
    timezone: str
    enabled: bool = False
    windows: tuple[WeeklyWindow, ...] = ()
    override_mode: str | None = None
    override_until_utc: int | None = None
    override_revision: int = 0
    weekly_revision: int = 0
    inactivity_minutes: int = 15

    @property
    def week(self):
        return self.weekly_revision, self.timezone

    @property
    def override(self):
        return self.override_revision, self.override_mode, self.override_until_utc

    @property
    def override_active(self):
        return None if self.override_mode is None else self.override_mode != "sleep"

    def __post_init__(self):
        if type(self.timezone) is not str:
            raise ValueError("Timezone must be an IANA key.")
        validate_timezone(self.timezone)
        if (
            type(self.inactivity_minutes) is not int
            or not 1 <= self.inactivity_minutes <= 35791394
        ):
            raise ValueError("Invalid local inactivity timeout.")
        _validate_windows(self.enabled, self.windows)
        _validate_override(self.override_mode, self.override_until_utc)
        if any(
            type(v) is not int or not 0 <= v <= MAX_COUNTER
            for v in (self.override_revision, self.weekly_revision)
        ):
            raise ValueError("Override revision must be a nonnegative integer.")


@dataclass(frozen=True)
class OperatingDecision:
    mode: str
    reason: Literal["schedule_disabled", "schedule", "override", "gap"]
    override_expired: bool = False

    @property
    def active(self):
        return self.mode != "sleep"


def _utc_seconds(now: datetime) -> float:
    if not isinstance(now, datetime) or now.utcoffset() != timedelta(0):
        raise ValueError("Supply an aware UTC datetime.")
    return now.timestamp()


def evaluate_operating_schedule(
    snapshot: OperatingSchedule, now: datetime, *, override_already_expired=False
) -> OperatingDecision:
    """Evaluate the current instant, honoring prior expiry of this exact override."""
    seconds = _utc_seconds(now)
    expired = snapshot.override_until_utc is not None and (
        override_already_expired or seconds >= snapshot.override_until_utc
    )
    if snapshot.override_mode is not None and not expired:
        return OperatingDecision(snapshot.override_mode, "override")
    if not snapshot.enabled:
        return OperatingDecision("presentation", "schedule_disabled", expired)
    local = now.astimezone(ZoneInfo(snapshot.timezone))
    minute = local.hour * 60 + local.minute
    for window in snapshot.windows:
        for day, start, end in window.pieces():
            if day == local.weekday() and start <= minute < end:
                return OperatingDecision(window.mode, "schedule", expired)
    return OperatingDecision("sleep", "schedule", expired)


def next_change(snapshot, now):
    """First baseline change across real minutes, including skipped and repeated hours."""
    if not snapshot.enabled:
        return None
    week = ["sleep"] * 10080
    for window in snapshot.windows:
        for day, start, end in window.pieces():
            week[day * 1440 + start : day * 1440 + end] = [window.mode] * (end - start)
    if len(set(week)) == 1:
        return None
    zone = ZoneInfo(snapshot.timezone)

    def mode(at):
        local = at.astimezone(zone)
        return week[local.weekday() * 1440 + local.hour * 60 + local.minute]

    initial = mode(now)
    at = now.replace(second=0, microsecond=0)
    for _ in range(15 * 1440):
        at += timedelta(minutes=1)
        current = mode(at)
        if current != initial:
            return at.astimezone(zone), current
    return None


def read_operating_schedule(session) -> OperatingSchedule:
    """Detach a bounded snapshot in a caller-owned transaction; reject damaged data."""
    # Raw values preserve malformed SQLite booleans instead of ORM coercion to True.
    row = session.execute(
        text(
            "SELECT id,timezone, schedule_enabled, schedule_override_mode, "
            "schedule_override_until_utc, schedule_override_revision, weekly_revision, inactivity_minutes "
            "FROM application_settings LIMIT 2"
        )
    ).all()
    if not row:
        raise DatabaseError("Application settings row is missing.")
    try:
        ((identity, timezone, enabled, active, until, revision, weekly, timeout),) = row
        if identity != 1 or type(enabled) is not int or enabled not in (0, 1):
            raise ValueError
        windows = tuple(
            WeeklyWindow(*values)
            for values in session.execute(
                select(
                    OperatingWindow.weekday,
                    OperatingWindow.start_minute,
                    OperatingWindow.end_minute,
                    OperatingWindow.mode,
                )
                .order_by(OperatingWindow.id)
                .limit(MAX_WINDOWS + 1)
            )
        )
        return OperatingSchedule(
            timezone,
            bool(enabled),
            windows,
            active,
            until,
            revision,
            weekly,
            timeout,
        )
    except ValueError as error:
        raise DatabaseError("Operating schedule settings are damaged.") from error


def get_operating_schedule(
    database: Database, *, nowait=False, bounded=False
) -> OperatingSchedule:
    with (
        database.transaction(panel=True)
        if bounded
        else database.transaction(nowait=nowait)
    ) as session:
        return read_operating_schedule(session)


def replace_operating_schedule(
    database: Database,
    enabled: bool,
    windows: tuple[WeeklyWindow, ...],
    *,
    expected=None,
) -> None:
    """Validate the complete replacement before deleting any persisted windows."""
    _validate_windows(enabled, windows)
    with database.transaction(write=True) as session:
        saved = read_operating_schedule(session)
        check_revision(saved.week, expected)
        session.execute(delete(OperatingWindow))
        session.add_all(
            OperatingWindow(
                weekday=w.weekday,
                start_minute=w.start_minute,
                end_minute=w.end_minute,
                mode=w.mode,
            )
            for w in windows
        )
        session.execute(
            update(ApplicationSettings)
            .where(ApplicationSettings.id == 1)
            .values(
                schedule_enabled=enabled,
                weekly_revision=increment(saved.weekly_revision),
            )
        )


def set_temporary_override(
    database: Database,
    active: bool | str,
    duration_minutes: int,
    *,
    now: datetime | None = None,
    clock=lambda: datetime.now(UTC),
    expected=None,
) -> None:
    if type(active) is bool:
        active = "presentation" if active else "sleep"
    if active not in MODES:
        raise ValueError("Choose a valid mode.")
    if (
        type(duration_minutes) is not int
        or not 1 <= duration_minutes <= MAX_OVERRIDE_MINUTES
    ):
        raise ValueError(
            "Override duration must be an integer from 1 to 10080 minutes."
        )
    with database.transaction(write=True) as session:
        saved = read_operating_schedule(session)
        check_revision(saved.override, expected)
        until = (
            floor(_utc_seconds(clock() if now is None else now)) + duration_minutes * 60
        )
        _validate_override(active, until)
        session.execute(
            update(ApplicationSettings)
            .where(ApplicationSettings.id == 1)
            .values(
                schedule_override_mode=active,
                schedule_override_until_utc=until,
                schedule_override_revision=increment(saved.override_revision),
            )
        )


def clear_temporary_override(database: Database, *, expected=None) -> None:
    with database.transaction(write=True) as session:
        saved = read_operating_schedule(session)
        check_revision(saved.override, expected)
        session.execute(
            update(ApplicationSettings)
            .where(ApplicationSettings.id == 1)
            .values(schedule_override_mode=None, schedule_override_until_utc=None)
        )


def clear_expired_override(
    database: Database, observed: OperatingSchedule, *, now: datetime, nowait=False
) -> bool:
    """Compare-clear only the observed expired save, preserving a replacement."""
    seconds = _utc_seconds(now)
    if observed.override_until_utc is None or seconds < observed.override_until_utc:
        return False
    return compare_clear_override(database, observed, nowait=nowait)


def compare_clear_override(
    database: Database, observed: OperatingSchedule, *, nowait=False
) -> bool:
    """Clear the exact observed save after the caller has established expiry."""
    if observed.override_until_utc is None:
        return False
    with database.transaction(write=True, nowait=nowait) as session:
        read_operating_schedule(session)
        result = session.execute(
            update(ApplicationSettings)
            .where(
                ApplicationSettings.id == 1,
                ApplicationSettings.schedule_override_revision
                == observed.override_revision,
                ApplicationSettings.schedule_override_until_utc
                == observed.override_until_utc,
                ApplicationSettings.schedule_override_mode == observed.override_mode,
            )
            .values(schedule_override_mode=None, schedule_override_until_utc=None)
        )
        return result.rowcount == 1
