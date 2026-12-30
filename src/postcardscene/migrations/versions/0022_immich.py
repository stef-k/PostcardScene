"""Existing connections have no Immich account binding."""

import sqlalchemy as sa
from alembic import op

revision = "0022_immich"
down_revision = "0021_weather"


def upgrade():
    op.add_column("provider_connection", sa.Column("immich_account", sa.String(36)))


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
