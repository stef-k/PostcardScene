"""Add instance identities in place to preserve incoming foreign keys."""

import secrets

import sqlalchemy as sa
from alembic import op

revision = "0016_photo_drafts"
down_revision = "0015_photo_picks"


def upgrade():
    # SQLite requires a constant default for ADD COLUMN on populated tables.
    # Reject that sentinel on all subsequent inserts.
    op.add_column(
        "source",
        sa.Column("instance", sa.String(64), nullable=False, server_default=""),
    )
    connection = op.get_bind()
    raw = connection.connection.driver_connection
    raw.create_function("new_instance", 0, lambda: secrets.token_hex(32))
    try:
        connection.exec_driver_sql("UPDATE source SET instance = new_instance()")
    finally:
        raw.create_function("new_instance", 0, None)
    op.create_index("ix_source_instance", "source", ["instance"], unique=True)
    op.execute("""CREATE TRIGGER require_instance BEFORE INSERT ON source
        WHEN length(NEW.instance) != 64 OR NEW.instance GLOB '*[^a-f0-9]*'
        BEGIN SELECT RAISE(ABORT, 'Invalid Source instance'); END""")
    op.execute("""CREATE TRIGGER preserve_instance BEFORE UPDATE OF instance ON source
        WHEN NEW.instance IS NOT OLD.instance
        BEGIN SELECT RAISE(ABORT, 'Immutable Source instance'); END""")
    op.create_table(
        "photo_draft",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "owner", sa.Integer, sa.ForeignKey("administrator.id"), nullable=False
        ),
        sa.Column("revision", sa.String(64), nullable=False),
        sa.Column("modified_ns", sa.BigInteger, nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("payload", sa.LargeBinary, nullable=False),
    )
    op.create_index("ix_draft_page", "photo_draft", ["owner", "modified_ns", "id"])
    if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Invalid references after Source migration.")


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
