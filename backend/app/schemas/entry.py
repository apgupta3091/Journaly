"""Request and response bodies for /entries."""

import uuid
from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models import EntrySource, EntryStatus

# About 10 minutes of speech is ~1,500 words (~9,000 characters). The cap leaves room for long
# entries while stopping someone from storing megabytes of text in one row.
TRANSCRIPT_MAX_LENGTH = 20_000
PREVIEW_LENGTH = 200

# strip_whitespace runs before min_length, so "   " is rejected as empty.
TranscriptText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TRANSCRIPT_MAX_LENGTH)
]


class EntryCreate(BaseModel):
    # extra="forbid": a typo like "transcirpt" is a 422, not silently ignored.
    model_config = ConfigDict(extra="forbid")

    transcript: TranscriptText
    # Defaults to "today" in the user's timezone (decided by the server, not the client's
    # clock). Set it to log an entry for an earlier day.
    entry_date: date | None = None


class EntryUpdate(BaseModel):
    """PATCH body: only the fields that are sent get changed."""

    model_config = ConfigDict(extra="forbid")

    transcript: TranscriptText | None = None
    entry_date: date | None = None


class EntryResponse(BaseModel):
    """One full entry. Internal fields (audio_s3_key, error_message) stay server-side."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entry_date: date
    source: EntrySource
    status: EntryStatus
    transcript: str | None
    duration_seconds: int | None
    created_at: datetime
    updated_at: datetime


class EntryListItem(BaseModel):
    """A row in the entry list. Carries a short preview instead of the whole transcript,
    so a page of 50 entries stays small. The client fetches the full entry when opened."""

    id: uuid.UUID
    entry_date: date
    source: EntrySource
    status: EntryStatus
    preview: str | None
    duration_seconds: int | None
    created_at: datetime


class EntryPage(BaseModel):
    items: list[EntryListItem]
    # Pass this back as ?cursor= to get the next page. null means there are no more entries.
    next_cursor: str | None = Field(
        description="Opaque token for the next page, or null on the last page."
    )
