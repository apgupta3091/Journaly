import uuid
from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.entry import Entry


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Cognito's stable user ID (the JWT "sub" claim). Email can change; this can't.
    cognito_sub: Mapped[str] = mapped_column(String(64), unique=True)
    # Optional: Cognito access tokens don't include email unless the pool adds it.
    email: Mapped[str | None] = mapped_column(String(320))
    display_name: Mapped[str | None] = mapped_column(String(100))
    # IANA name such as "America/New_York". It decides which calendar day an entry belongs
    # to, and when "this week" ends for recaps.
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")

    entries: Mapped[list["Entry"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,  # let Postgres ON DELETE CASCADE remove entries
        # Async sessions can't lazy-load on attribute access. "raise" turns a forgotten
        # selectinload() into a clear error instead of a confusing MissingGreenlet crash.
        lazy="raise",
    )
