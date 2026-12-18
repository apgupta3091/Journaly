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
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Entry, EntrySource, EntryStatus, User
from app.schemas.entry import AUDIO_CONTENT_TYPES
from app.services.entry_status import transition
from app.storage.audio import AudioStorage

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


class NotAwaitingUploadError(Exception):
    """Not an audio entry waiting for its upload (text entry, or already uploaded/failed)."""


class UploadMissingError(Exception):
    """upload-complete was called but no audio object exists in S3 yet."""


class UploadTooLargeError(Exception):
    """The uploaded file is over the size limit. It has been deleted; upload again."""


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
        # (A TRANSCRIBED entry is already waiting for analysis, so it stays as it is.)
        if entry.status == EntryStatus.ANALYZED:
            transition(entry, EntryStatus.TRANSCRIBED)

    await session.commit()
    return entry


async def delete_entry(session: AsyncSession, user: User, entry_id: uuid.UUID) -> None:
    # The audio object in S3 isn't deleted here yet. A bucket lifecycle rule or the account
    # deletion PR will clean up orphaned audio, so a slow S3 call never blocks a delete.
    entry = await get_entry(session, user, entry_id)
    await session.delete(entry)
    await session.commit()


# ---------------------------------------------------------------- audio upload


async def create_audio_entry(
    session: AsyncSession, user: User, *, entry_date: date | None
) -> Entry:
    """A voice entry with no audio yet. It waits at PENDING_UPLOAD until the upload lands."""
    if entry_date is None:
        entry_date = today_for(user)
    else:
        _check_entry_date(user, entry_date)

    entry = Entry(
        user_id=user.id,
        entry_date=entry_date,
        source=EntrySource.AUDIO,
        status=EntryStatus.PENDING_UPLOAD,
    )
    session.add(entry)
    await session.commit()
    return entry


def _audio_key(entry: Entry, content_type: str) -> str:
    # The server decides the key, never the client: otherwise a client could overwrite
    # another user's file or write anywhere in the bucket. Grouping by user_id (our internal
    # ID, not the Cognito sub) makes "delete all of this user's audio" a single prefix.
    return f"audio/{entry.user_id}/{entry.id}.{AUDIO_CONTENT_TYPES[content_type]}"


def _require_pending_upload(entry: Entry) -> None:
    if entry.source != EntrySource.AUDIO or entry.status != EntryStatus.PENDING_UPLOAD:
        raise NotAwaitingUploadError


@dataclass(frozen=True)
class UploadUrl:
    url: str
    content_type: str
    expires_at: datetime


async def create_upload_url(
    session: AsyncSession,
    storage: AudioStorage,
    user: User,
    entry_id: uuid.UUID,
    *,
    content_type: str,
    expires_in: int,
) -> UploadUrl:
    """A presigned PUT URL for this entry's audio.

    Can be called again while the entry is still pending (say the URL expired before the
    upload finished); each call replaces the stored key, so the latest URL is the one that
    upload-complete checks.
    """
    entry = await get_entry(session, user, entry_id)
    _require_pending_upload(entry)

    key = _audio_key(entry, content_type)
    # Taken before signing, so the expiry we report is never later than the real one.
    expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)
    url = storage.presigned_put_url(key, content_type, expires_in)

    entry.audio_s3_key = key
    await session.commit()
    return UploadUrl(url=url, content_type=content_type, expires_at=expires_at)


async def complete_upload(
    session: AsyncSession,
    storage: AudioStorage,
    user: User,
    entry_id: uuid.UUID,
    *,
    max_bytes: int,
) -> Entry:
    """Confirm the audio is in S3 and move the entry from PENDING_UPLOAD to UPLOADED.

    We check S3 ourselves rather than trusting the client's word that the upload worked.
    In PR 13 an S3 "object created" event (S3 -> SQS -> Lambda) will start transcription;
    this call stays as the quick way for the app to learn the upload was accepted.
    """
    entry = await get_entry(session, user, entry_id)

    # Idempotent: if the app retries after a dropped response, the upload already succeeded,
    # so answer with the entry instead of an error.
    if entry.source == EntrySource.AUDIO and entry.status not in (
        EntryStatus.PENDING_UPLOAD,
        EntryStatus.FAILED,
    ):
        return entry

    _require_pending_upload(entry)
    if entry.audio_s3_key is None:  # upload-url was never requested
        raise UploadMissingError

    size = await storage.object_size(entry.audio_s3_key)
    if size is None:
        raise UploadMissingError
    # A presigned PUT can't cap the file size (only a presigned POST can), so the limit is
    # enforced here. Delete the oversized file and stay at PENDING_UPLOAD so the user can
    # upload a smaller one.
    if size > max_bytes:
        await storage.delete(entry.audio_s3_key)
        raise UploadTooLargeError

    transition(entry, EntryStatus.UPLOADED)
    await session.commit()
    return entry
