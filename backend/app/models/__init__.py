"""Import every model here so ``Base.metadata`` knows about all tables.

Alembic's autogenerate compares ``Base.metadata`` against the live database, so a model
that isn't imported here would look like a table to drop.
"""

from app.models.entry import Entry, EntrySource, EntryStatus
from app.models.processed_message import ProcessedMessage
from app.models.user import User

__all__ = ["Entry", "EntrySource", "EntryStatus", "ProcessedMessage", "User"]
