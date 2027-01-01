"""Add the shared renewable local timeout to existing mode settings."""

import sqlalchemy as sa
from alembic import op

revision = "0025_inactivity"
down_revision = "0024_modes"


def upgrade():
    with op.batch_alter_table("application_settings") as batch:
        batch.add_column(
            sa.Column(
                "inactivity_minutes", sa.Integer, nullable=False, server_default="15"
            )
        )
        batch.create_check_constraint(
            "local_timeout",
            "typeof(inactivity_minutes) = 'integer' AND inactivity_minutes BETWEEN 1 AND 35791394",
        )
