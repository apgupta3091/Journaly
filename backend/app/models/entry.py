import uuid
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import Date, Enum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.user import User


class EntrySource(StrEnum):
    AUDIO = "audio"
    TEXT = "text"


class EntryStatus(StrEnum):
    """Lifecycle of an entry. Audio goes through every state; text starts at TRANSCRIBED.

    pending_upload -> uploaded -> transcribing -> transcribed -> analyzed
    Any step can move to failed.
    """

    PENDING_UPLOAD = "pending_upload"
    UPLOADED = "uploaded"
    TRANSCRIBING = "transcribing"
    TRANSCRIBED = "transcribed"
    ANALYZED = "analyzed"
    FAILED = "failed"


def _enum_column(enum_cls: type[StrEnum]) -> Enum:
    # Store enums as VARCHAR plus a CHECK constraint, not a native Postgres ENUM type.
    # Adding a value to a native ENUM needs an awkward migration; changing a CHECK is easy.
    return Enum(
        enum_cls,
        native_enum=False,
        create_constraint=True,  # off by default; without it Postgres accepts any string
        length=32,
        values_callable=lambda cls: [member.value for member in cls],
        validate_strings=True,
    )


class Entry(TimestampMixin, Base):
    __tablename__ = "entries"
    __table_args__ = (
        # Serves both common queries:
        #   - "this user's entries between two dates" (uses the leading user_id, entry_date)
        #   - the paginated entry list, sorted newest first by (entry_date, created_at, id).
        #     Postgres can walk a B-tree index backwards, so ascending columns still serve a
        #     DESC sort, and the cursor's row comparison becomes an index range scan.
        Index(
            "ix_entries_user_id_entry_date_created_at_id",
            "user_id",
            "entry_date",
            "created_at",
            "id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # The calendar day in the user's timezone, not the UTC date the row was created.
    entry_date: Mapped[date] = mapped_column(Date)
    source: Mapped[EntrySource] = mapped_column(_enum_column(EntrySource))
    status: Mapped[EntryStatus] = mapped_column(_enum_column(EntryStatus))

    transcript: Mapped[str | None] = mapped_column(Text)
    audio_s3_key: Mapped[str | None] = mapped_column(String(1024))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    # Short error code or sanitized message only. Never copy transcript text or raw
    # provider responses in here: journal content is personal data.
    error_message: Mapped[str | None] = mapped_column(Text)

    # lazy="raise": load explicitly with selectinload/joinedload (see User.entries).
    user: Mapped["User"] = relationship(back_populates="entries", lazy="raise")
