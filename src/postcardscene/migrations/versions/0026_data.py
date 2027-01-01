"""Preserve utility order while allowing multiple mappings from one Source."""

import sqlalchemy as sa
from alembic import op

revision = "0026_data"
down_revision = "0025_inactivity"


def upgrade():
    op.create_table(
        "second_feed",
        sa.Column(
            "widget_id",
            sa.Integer,
            sa.ForeignKey("widget.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "source_id",
            sa.Integer,
            sa.ForeignKey("source.id", ondelete="RESTRICT"),
            nullable=False,
        ),
    )
    op.rename_table("utility_component", "previous_component")
    op.create_table(
        "utility_component",
        sa.Column("position", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column(
            "source_id", sa.Integer, sa.ForeignKey("source.id", ondelete="RESTRICT")
        ),
        sa.Column("instance", sa.String(64)),
        sa.Column("options", sa.JSON, nullable=False),
        sa.Column("mapping_id", sa.String(32)),
        sa.CheckConstraint("position BETWEEN 0 AND 3", name="position"),
        sa.CheckConstraint(
            """(kind IN ('clock','date') AND source_id IS NULL AND instance IS NULL AND mapping_id IS NULL)
            OR (source_id IS NOT NULL AND instance IS NOT NULL AND (
            (kind IN ('weather','feed') AND mapping_id IS NULL)
            OR (kind='mapped' AND mapping_id IS NOT NULL AND length(mapping_id)=32)))""",
            name="binding",
        ),
    )
    op.execute("""INSERT INTO utility_component(position,kind,source_id,instance,options)
        SELECT position,kind,source_id,instance,options FROM previous_component""")
    op.drop_table("previous_component")
    for key in ("source_id", "instance"):
        op.create_index(
            "single_" + key,
            "utility_component",
            [key],
            unique=True,
            sqlite_where=sa.text("mapping_id IS NULL"),
        )
        op.create_index(
            "mapped_" + key, "utility_component", [key, "mapping_id"], unique=True
        )


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
