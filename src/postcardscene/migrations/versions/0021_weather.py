"""Existing shows are unchanged and utility Weather starts Off."""

import sqlalchemy as sa
from alembic import op

revision = "0021_weather"
down_revision = "0020_connections"


def upgrade():
    table = op.create_table(
        "utility_weather",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "source_id", sa.Integer, sa.ForeignKey("source.id", ondelete="RESTRICT")
        ),
        sa.Column("revision", sa.String(32), nullable=False),
        sa.Column("units", sa.String(1), nullable=False),
        sa.CheckConstraint("id=1 AND units IN ('C','F')", name="settings"),
    )
    op.bulk_insert(table, [dict(id=1, revision="0" * 32, units="C", source_id=None)])


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
