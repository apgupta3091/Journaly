from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ProcessedMessage(Base):
    """One row per queue message a worker has finished: the idempotency record.

    SQS delivers "at least once", so the same message can arrive twice. Before running a
    handler, the worker inserts this row in the handler's own transaction. A second copy hits
    the primary key and is skipped; a handler that fails rolls the row back, so a retry runs.
    """

    __tablename__ = "processed_messages"

    # Composite key: two message types may reasonably use the same key (e.g. an entry ID).
    message_type: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
