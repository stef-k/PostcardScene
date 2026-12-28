"""Durable draft records and restore-time invalidation."""

import secrets

from sqlalchemy import BigInteger, ForeignKey, Index, String, func, update
from sqlalchemy.orm import Mapped, mapped_column

from postcardscene.accounts import Administrator
from postcardscene.persistence import Base


class PhotoDraft(Base):
    __tablename__ = "photo_draft"
    __table_args__ = (Index("ix_draft_page", "owner", "modified_ns", "id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner: Mapped[int] = mapped_column(ForeignKey("administrator.id"))
    revision: Mapped[str] = mapped_column(String(64))
    modified_ns: Mapped[int] = mapped_column(BigInteger)
    name: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(16), server_default="photo")
    payload: Mapped[bytes]


def new_token():
    return secrets.token_hex(32)


def revoke_restored_access(session):
    """Rotate each revision independently without materializing draft contents."""
    raw = session.connection().connection.driver_connection
    raw.create_function("fresh_revision", 0, new_token)
    try:
        session.execute(update(Administrator).values(session_id=new_token()))
        session.execute(update(PhotoDraft).values(revision=func.fresh_revision()))
    finally:
        raw.create_function("fresh_revision", 0, None)
