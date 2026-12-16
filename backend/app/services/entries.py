"""Business logic for journal entries.

Every function takes the owning ``User`` and filters by ``user.id`` inside the query itself.
Looking up an entry by ID alone and checking the owner afterwards would also work, but it's
easy to forget the check in one place. Putting the owner in the WHERE clause makes "someone
else's entry" and "no such entry" the same result: not found.
"""

import base64
import binascii
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Entry, EntrySource, EntryStatus, User

# Statuses where a transcript exists and can be edited. Audio entries earlier in the pipeline
# don't have one yet, and the transcription worker will overwrite it.
EDITABLE_STATUSES = frozenset({EntryStatus.TRANSCRIBED, EntryStatus.ANALYZED})


class EntryNotFoundError(Exception):
    """No entry with that ID belongs to this user."""


class EntryNotEditableError(Exception):
    """The entry is still being processed, so its transcript can't be changed yet."""


class FutureEntryDateError(Exception):
    """entry_date is after today in the user's timezone."""


class InvalidCursorError(Exception):
    """The pagination cursor couldn't be decoded."""


def today_for(user: User) -> date:
    """The current calendar date where the user is, which may differ from the UTC date."""
    return datetime.now(ZoneInfo(user.timezone)).date()


def _check_entry_date(user: User, entry_date: date) -> None:
    if entry_date > today_for(user):
        raise FutureEntryDateError


# ---------------------------------------------------------------- cursor pagination
#
# Why a cursor instead of ?page=3 (OFFSET)?
#   - OFFSET 1000 makes Postgres read and throw away 1000 rows, so deep pages get slow.
#   - If a new entry is added while the user scrolls, OFFSET shifts everything by one and the
#     user sees an entry twice. A cursor says "continue after this exact row" instead.
#
# The cursor holds the sort key of the last row on the page: (entry_date, created_at, id).
# id breaks ties, because two entries can share a date and even a created_at timestamp.
# It's base64-encoded JSON: opaque to clients, but not secret or signed. A forged cursor only
# changes where the user's own list starts, since the query is still scoped to their user_id.


@dataclass(frozen=True)
class Cursor:
    entry_date: date
    created_at: datetime
    id: uuid.UUID

    def encode(self) -> str:
        payload = {
            "d": self.entry_date.isoformat(),
            "c": self.created_at.isoformat(),  # keeps microseconds and the UTC offset
            "i": str(self.id),
        }
        raw = json.dumps(payload, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @classmethod
    def decode(cls, token: str) -> "Cursor":
        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
            payload = json.loads(raw)
            return cls(
                entry_date=date.fromisoformat(payload["d"]),
                created_at=datetime.fromisoformat(payload["c"]),
                id=uuid.UUID(payload["i"]),
            )
        except (binascii.Error, UnicodeDecodeError, ValueError, KeyError, TypeError) as exc:
            # json.JSONDecodeError is a ValueError subclass, so it's covered too.
            raise InvalidCursorError from exc

    @classmethod
    def after(cls, entry: Entry) -> "Cursor":
        return cls(entry_date=entry.entry_date, created_at=entry.created_at, id=entry.id)


@dataclass(frozen=True)
class Page:
    entries: list[Entry]
    next_cursor: str | None


async def list_entries(
    session: AsyncSession, user: User, *, limit: int, cursor: str | None = None
) -> Page:
    """One page of the user's entries, newest first."""
    sort_key = tuple_(Entry.entry_date, Entry.created_at, Entry.id)
    query = (
        select(Entry)
        .where(Entry.user_id == user.id)
        .order_by(Entry.entry_date.desc(), Entry.created_at.desc(), Entry.id.desc())
        # Ask for one extra row: if it comes back, there's another page.
        .limit(limit + 1)
    )
    if cursor is not None:
        after = Cursor.decode(cursor)
        # A row comparison: (a, b, c) < (x, y, z) compares column by column, like sorting
        # tuples in Python. Postgres turns it into a range scan on the matching index.
        query = query.where(sort_key < tuple_(after.entry_date, after.created_at, after.id))

    entries = list(await session.scalars(query))
    if len(entries) > limit:
        entries = entries[:limit]
        return Page(entries=entries, next_cursor=Cursor.after(entries[-1]).encode())
    return Page(entries=entries, next_cursor=None)


# ---------------------------------------------------------------- CRUD


async def get_entry(session: AsyncSession, user: User, entry_id: uuid.UUID) -> Entry:
    entry = await session.scalar(
        select(Entry).where(Entry.id == entry_id, Entry.user_id == user.id)
    )
    if entry is None:
        raise EntryNotFoundError
    return entry


async def create_text_entry(
    session: AsyncSession, user: User, *, transcript: str, entry_date: date | None
) -> Entry:
    """A typed entry. It skips upload and transcription and starts at TRANSCRIBED, ready for
    the analysis step that comes in a later PR."""
    if entry_date is None:
        entry_date = today_for(user)
    else:
        _check_entry_date(user, entry_date)

    entry = Entry(
        user_id=user.id,
        entry_date=entry_date,
        source=EntrySource.TEXT,
        status=EntryStatus.TRANSCRIBED,
        transcript=transcript,
    )
    session.add(entry)
    await session.commit()
    return entry


async def update_entry(
    session: AsyncSession,
    user: User,
    entry_id: uuid.UUID,
    *,
    transcript: str | None = None,
    entry_date: date | None = None,
) -> Entry:
    entry = await get_entry(session, user, entry_id)

    if entry_date is not None:
        _check_entry_date(user, entry_date)
        entry.entry_date = entry_date

    if transcript is not None and transcript != entry.transcript:
        if entry.status not in EDITABLE_STATUSES:
            raise EntryNotEditableError
        entry.transcript = transcript
        # The old analysis described the old text. Step back so the entry gets analyzed again.
        entry.status = EntryStatus.TRANSCRIBED

    await session.commit()
    return entry


async def delete_entry(session: AsyncSession, user: User, entry_id: uuid.UUID) -> None:
    # Audio in S3 isn't cleaned up yet: entries don't have audio until the upload flow lands.
    # Account deletion (a later PR) will remove S3 objects along with rows.
    entry = await get_entry(session, user, entry_id)
    await session.delete(entry)
    await session.commit()
