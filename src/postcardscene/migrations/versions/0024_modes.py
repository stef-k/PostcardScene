"""Preserve binary authority as explicit operating modes."""

import sqlalchemy as sa
from alembic import op

from postcardscene.persistence import DatabaseError, check_integrity
from postcardscene.settings import validate_timezone

revision = "0024_modes"
down_revision = "0023_saver"


def legacy(connection):
    rows = connection.exec_driver_sql(
        "SELECT id,timezone,schedule_enabled,schedule_override_active,schedule_override_until_utc,schedule_override_revision FROM application_settings LIMIT 2"
    ).all()
    windows = connection.exec_driver_sql(
        "SELECT id,weekday,start_minute,end_minute FROM operating_window ORDER BY id LIMIT 65"
    ).all()
    try:
        ((identity, zone, enabled, active, until, revision_number),) = rows
        validate_timezone(zone)
        if (
            identity != 1
            or type(enabled) is not int
            or enabled not in (0, 1)
            or len(windows) > 64
        ):
            raise ValueError
        if active is not None and (type(active) is not int or active not in (0, 1)):
            raise ValueError
        if (active is None) != (until is None):
            raise ValueError
        for counter in (revision_number, until if until is not None else 0):
            if type(counter) is not int or counter < 0:
                raise ValueError
        for _, day, start, end in windows:
            if any(type(n) is not int for n in (day, start, end)) or not (
                0 <= day <= 6 and 0 <= start < end <= 1440
            ):
                raise ValueError
    except (ValueError, TypeError) as error:
        raise DatabaseError("Damaged legacy operating schedule.") from error
    return windows, (identity, zone, enabled, active, until, revision_number)


def upgrade():
    connection = op.get_bind()
    windows, settings = legacy(connection)
    op.add_column(
        "application_settings", sa.Column("schedule_override_mode", sa.String())
    )
    op.execute(
        "UPDATE application_settings SET schedule_override_mode=CASE schedule_override_active WHEN 1 THEN 'presentation' WHEN 0 THEN 'sleep' END"
    )
    with op.batch_alter_table("application_settings") as batch:
        batch.drop_constraint("schedule_override_bool", type_="check")
        batch.drop_constraint("schedule_override_pair", type_="check")
        batch.drop_column("schedule_override_active")
        batch.add_column(
            sa.Column(
                "weekly_revision", sa.Integer(), nullable=False, server_default="0"
            )
        )
        batch.create_check_constraint(
            "weekly_revision",
            "typeof(weekly_revision) = 'integer' AND weekly_revision >= 0",
        )
        batch.create_check_constraint(
            "schedule_override_mode",
            "schedule_override_mode IN ('presentation','screensaver','sleep')",
        )
        batch.create_check_constraint(
            "schedule_override_pair",
            "(schedule_override_mode IS NULL) = (schedule_override_until_utc IS NULL)",
        )
    with op.batch_alter_table("operating_window") as batch:
        batch.drop_constraint("day_local_interval", type_="check")
        batch.add_column(
            sa.Column(
                "mode", sa.String(), nullable=False, server_default="presentation"
            )
        )
        batch.create_check_constraint("distinct_minutes", "start_minute != end_minute")
        batch.create_check_constraint(
            "window_mode", "mode IN ('presentation','screensaver','sleep')"
        )
    op.execute("""CREATE TRIGGER operating_window_limit BEFORE INSERT ON operating_window
        WHEN (SELECT count(*) FROM operating_window) >= 64
        BEGIN SELECT RAISE(ABORT, 'At most 64 operating windows are allowed'); END""")
    if connection.exec_driver_sql(
        "SELECT * FROM operating_window ORDER BY id LIMIT 65"
    ).all() != [(*row, "presentation") for row in windows]:
        raise DatabaseError("Operating windows changed during migration.")
    identity, zone, enabled, active, until, counter = settings
    mapped = connection.exec_driver_sql(
        "SELECT id,timezone,schedule_enabled,schedule_override_mode,schedule_override_until_utc,schedule_override_revision,weekly_revision FROM application_settings"
    ).all()
    mode = {None: None, 0: "sleep", 1: "presentation"}[active]
    if mapped != [(identity, zone, enabled, mode, until, counter, 0)]:
        raise DatabaseError("Operating settings changed during migration.")
    check_integrity(connection)


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
