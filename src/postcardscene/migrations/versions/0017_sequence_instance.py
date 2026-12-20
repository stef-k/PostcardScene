"""Add instance identities in place to preserve incoming foreign keys."""

import secrets

import sqlalchemy as sa
from alembic import op

revision = "0017_sequence_instance"
down_revision = "0016_photo_drafts"


def upgrade():
    # SQLite requires a constant default for ADD COLUMN on populated tables.
    # Reject that sentinel on all subsequent inserts.
    op.add_column(
        "sequence",
        sa.Column("instance", sa.String(64), nullable=False, server_default=""),
    )
    connection = op.get_bind()
    raw = connection.connection.driver_connection
    raw.create_function("new_instance", 0, lambda: secrets.token_hex(32))
    try:
        connection.exec_driver_sql("UPDATE sequence SET instance = new_instance()")
    finally:
        raw.create_function("new_instance", 0, None)
    op.create_index("ix_sequence_instance", "sequence", ["instance"], unique=True)
    op.execute("""CREATE TRIGGER require_sequence_instance BEFORE INSERT ON sequence
        WHEN typeof(NEW.instance) != 'text' OR length(NEW.instance) != 64
          OR instr(NEW.instance, char(0)) OR NEW.instance GLOB '*[^a-f0-9]*'
        BEGIN SELECT RAISE(ABORT, 'Invalid Sequence instance'); END""")
    op.execute("""CREATE TRIGGER preserve_sequence_instance BEFORE UPDATE OF instance ON sequence
        WHEN NEW.instance IS NOT OLD.instance
        BEGIN SELECT RAISE(ABORT, 'Immutable Sequence instance'); END""")
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Invalid references after Sequence migration.")


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
