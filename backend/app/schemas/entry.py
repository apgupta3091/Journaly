"""Request and response bodies for /entries."""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Discriminator, Field, StringConstraints, Tag

from app.models import EntrySource, EntryStatus

# About 10 minutes of speech is ~1,500 words (~9,000 characters). The cap leaves room for long
# entries while stopping someone from storing megabytes of text in one row.
TRANSCRIPT_MAX_LENGTH = 20_000
PREVIEW_LENGTH = 200

# strip_whitespace runs before min_length, so "   " is rejected as empty.
TranscriptText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TRANSCRIPT_MAX_LENGTH)
]


class TextEntryCreate(BaseModel):
    """A typed entry. ``source`` may be omitted, so clients written before audio existed
    keep working unchanged."""

    # extra="forbid": a typo like "transcirpt" is a 422, not silently ignored.
    model_config = ConfigDict(extra="forbid")

    source: Literal["text"] = "text"
    transcript: TranscriptText
    # Defaults to "today" in the user's timezone (decided by the server, not the client's
    # clock). Set it to log an entry for an earlier day.
    entry_date: date | None = None


class AudioEntryCreate(BaseModel):
    """A voice entry. It has no transcript yet: the client creates the entry, asks for an
    upload URL, uploads the audio to S3, then calls upload-complete."""

    model_config = ConfigDict(extra="forbid")

    source: Literal["audio"]
    entry_date: date | None = None


def _entry_source(body: Any) -> str:
    # A missing "source" means text (the original API). Anything else is passed through, so
    # an unknown value gets a clear "doesn't match any variant" 422.
    if isinstance(body, dict):
        return str(body.get("source", "text"))
    return str(getattr(body, "source", "text"))


# A discriminated union: Pydantic reads "source" first and validates against only that model,
# which gives precise errors ("transcript: field required") instead of one error per variant.
EntryCreate = Annotated[
    Annotated[TextEntryCreate, Tag("text")] | Annotated[AudioEntryCreate, Tag("audio")],
    Discriminator(_entry_source),
]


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


# Formats the mobile app may upload, and the file extension each is stored under. All are
# formats AWS Transcribe accepts. The client picks from this list; the server picks the key.
AUDIO_CONTENT_TYPES: dict[str, str] = {
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",  # what iOS reports for .m4a recordings
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/webm": "webm",
}

AudioContentType = Literal["audio/mp4", "audio/x-m4a", "audio/mpeg", "audio/wav", "audio/webm"]


class UploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_type: AudioContentType


class UploadUrlResponse(BaseModel):
    url: str
    method: Literal["PUT"] = "PUT"
    # The upload must send exactly these headers: Content-Type is part of the signature, so
    # S3 rejects an upload whose type differs from the one requested here.
    headers: dict[str, str]
    expires_at: datetime
