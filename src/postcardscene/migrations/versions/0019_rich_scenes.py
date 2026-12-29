"""Preserve original graphs and draft payloads, with explicit execution opt-in."""

import sqlalchemy as sa
from alembic import op

revision = "0019_rich_scenes"
down_revision = "0018_source_instance"


def upgrade():
    op.add_column(
        "photo_draft",
        sa.Column("kind", sa.String(16), nullable=False, server_default="photo"),
    )
    op.add_column(
        "scene",
        sa.Column("execution", sa.String(16), nullable=False, server_default="legacy"),
    )
    op.add_column("scene", sa.Column("transition", sa.String(16)))
    for field in ("x", "y", "width", "height", "opacity"):
        op.add_column("scene_placement", sa.Column(field, sa.Integer()))
    op.add_column("scene_placement", sa.Column("fit", sa.String(16)))
    for table in ("scene", "widget"):
        op.add_column(
            table,
            sa.Column("instance", sa.String(64), nullable=False, server_default=""),
        )
        op.execute(f"UPDATE {table} SET instance = lower(hex(randomblob(32)))")
        op.create_index(f"ix_{table}_instance", table, ["instance"], unique=True)
        op.execute(f"""CREATE TRIGGER preserve_{table}_instance BEFORE UPDATE OF instance ON {table}
            WHEN NEW.instance IS NOT OLD.instance
            BEGIN SELECT RAISE(ABORT, 'Immutable instance'); END""")
        op.execute(f"""CREATE TRIGGER require_{table}_instance BEFORE INSERT ON {table}
            WHEN typeof(NEW.instance) != 'text' OR length(NEW.instance) != 64
              OR instr(NEW.instance, char(0)) OR NEW.instance GLOB '*[^a-f0-9]*'
            BEGIN SELECT RAISE(ABORT, 'Invalid instance'); END""")
    if op.get_bind().exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Invalid references after Scene migration.")


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
