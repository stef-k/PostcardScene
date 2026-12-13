"""Preserve existing whole-source Widgets and own photo paths independently."""

import sqlalchemy as sa
from alembic import op

revision = "0015_photo_picks"
down_revision = "0014_signal_cec"


def upgrade():
    op.add_column(
        "widget",
        sa.Column(
            "selection_mode", sa.String(8), nullable=False, server_default="whole"
        ),
    )
    op.create_table(
        "widget_photo",
        sa.Column(
            "widget_id",
            sa.Integer,
            sa.ForeignKey("widget.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("relative_path", sa.String, primary_key=True),
    )


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
