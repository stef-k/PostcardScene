"""Distinguish temporary override saves even at identical wall-clock values."""

from alembic import op

revision = "0013_override_revision"
down_revision = "0012_backup_policy"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE application_settings ADD COLUMN "
        "schedule_override_revision INTEGER NOT NULL DEFAULT 0 "
        "CONSTRAINT ck_application_settings_schedule_override_revision "
        "CHECK (typeof(schedule_override_revision) = 'integer' "
        "AND schedule_override_revision >= 0)"
    )


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
