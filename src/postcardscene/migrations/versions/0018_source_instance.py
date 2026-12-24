"""Require the same hexadecimal text representation for Source and Sequence."""

from alembic import op

from postcardscene.persistence import DatabaseError

revision = "0018_source_instance"
down_revision = "0017_sequence_instance"

INVALID = """typeof({value}) != 'text' OR length({value}) != 64
    OR instr({value}, char(0)) OR {value} GLOB '*[^a-f0-9]*'"""


def upgrade():
    invalid = INVALID.format(value="instance")
    if (
        op.get_bind()
        .exec_driver_sql(f"SELECT 1 FROM source WHERE {invalid} LIMIT 1")
        .first()
    ):
        raise DatabaseError("Invalid Source instance. Refusing to migrate.")

    op.execute("DROP TRIGGER require_instance")
    op.execute(f"""CREATE TRIGGER require_instance BEFORE INSERT ON source
        WHEN {INVALID.format(value="NEW.instance")}
        BEGIN SELECT RAISE(ABORT, 'Invalid Source instance'); END""")


def downgrade():
    raise NotImplementedError("Downgrade is not supported.")
