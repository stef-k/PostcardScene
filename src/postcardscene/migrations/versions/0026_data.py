"""Preserve utility order while allowing multiple mappings from one Source."""

import sqlalchemy as sa
from alembic import op

revision = "0026_data"
down_revision = "0025_inactivity"


def upgrade():
    op.execute("""CREATE TABLE second_feed(
        widget_id INTEGER PRIMARY KEY REFERENCES widget(id) ON DELETE CASCADE,
        source_id INTEGER NOT NULL REFERENCES source(id) ON DELETE RESTRICT)""")
    op.rename_table("utility_component", "previous_component")
    op.execute("""CREATE TABLE utility_component(
        position INTEGER PRIMARY KEY CHECK(position BETWEEN 0 AND 3),
        kind VARCHAR(8) NOT NULL,
        source_id INTEGER REFERENCES source(id) ON DELETE RESTRICT,
        instance VARCHAR(64), options JSON NOT NULL, mapping_id VARCHAR(32),
        CHECK((kind IN ('clock','date') AND source_id IS NULL AND instance IS NULL AND mapping_id IS NULL)
        OR (source_id IS NOT NULL AND instance IS NOT NULL AND (
        (kind IN ('weather','feed') AND mapping_id IS NULL)
        OR (kind='mapped' AND mapping_id IS NOT NULL AND length(mapping_id)=32)))))""")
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
