"""Journal entries: create, list, read, edit, delete, and the audio upload steps.

Routes stay thin: parse the request, call the service, and translate service errors into
HTTP status codes. The rules themselves live in app/services/entries.py.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUser
from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.models import Entry
from app.schemas.entry import (
    PREVIEW_LENGTH,
    AudioEntryCreate,
    EntryCreate,
    EntryListItem,
    EntryPage,
    EntryResponse,
    EntryUpdate,
    UploadUrlRequest,
    UploadUrlResponse,
)
from app.services import entries as service
from app.storage.audio import AudioStorage, StorageUnavailableError, get_audio_storage

router = APIRouter(tags=["entries"])

Session = Annotated[AsyncSession, Depends(get_db_session)]
Storage = Annotated[AudioStorage, Depends(get_audio_storage)]
AppSettings = Annotated[Settings, Depends(get_settings)]

# Documented in the OpenAPI schema so /docs shows every status a client should handle.
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"description": "No such entry for this user"}
}


def _not_found() -> HTTPException:
    # Same answer whether the entry doesn't exist or belongs to someone else, so the API never
    # confirms that another user's entry ID is real.
    return HTTPException(status.HTTP_404_NOT_FOUND, "Entry not found")


def _future_date() -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "entry_date can't be in the future")


def _storage_unavailable() -> HTTPException:
    # S3 is our dependency, so its failure is a 503 ("try again later"), not the client's
    # fault. The details were already logged in app/storage/audio.py.
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, "Audio storage is temporarily unavailable"
    )


def _not_awaiting_upload() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, "Entry is not waiting for an audio upload")


_UPLOAD_ERRORS: dict[int | str, dict[str, Any]] = _NOT_FOUND | {
    status.HTTP_409_CONFLICT: {"description": "Entry is not waiting for an audio upload"},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Audio storage is unavailable"},
}


def _to_list_item(entry: Entry) -> EntryListItem:
    preview = entry.transcript[:PREVIEW_LENGTH] if entry.transcript else None
    return EntryListItem(
        id=entry.id,
        entry_date=entry.entry_date,
        source=entry.source,
        status=entry.status,
        preview=preview,
        duration_seconds=entry.duration_seconds,
        created_at=entry.created_at,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_entry(body: EntryCreate, user: CurrentUser, session: Session) -> EntryResponse:
    try:
        if isinstance(body, AudioEntryCreate):
            entry = await service.create_audio_entry(session, user, entry_date=body.entry_date)
        else:
            entry = await service.create_text_entry(
                session, user, transcript=body.transcript, entry_date=body.entry_date
            )
    except service.FutureEntryDateError as exc:
        raise _future_date() from exc
    return EntryResponse.model_validate(entry)


@router.get("", responses={status.HTTP_400_BAD_REQUEST: {"description": "Invalid cursor"}})
async def list_entries(
    user: CurrentUser,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> EntryPage:
    try:
        page = await service.list_entries(session, user, limit=limit, cursor=cursor)
    except service.InvalidCursorError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid cursor") from exc
    return EntryPage(
        items=[_to_list_item(entry) for entry in page.entries], next_cursor=page.next_cursor
    )


@router.get("/{entry_id}", responses=_NOT_FOUND)
async def read_entry(entry_id: uuid.UUID, user: CurrentUser, session: Session) -> EntryResponse:
    try:
        entry = await service.get_entry(session, user, entry_id)
    except service.EntryNotFoundError as exc:
        raise _not_found() from exc
    return EntryResponse.model_validate(entry)


@router.patch(
    "/{entry_id}",
    responses=_NOT_FOUND
    | {status.HTTP_409_CONFLICT: {"description": "Entry is still being processed"}},
)
async def update_entry(
    entry_id: uuid.UUID, body: EntryUpdate, user: CurrentUser, session: Session
) -> EntryResponse:
    try:
        entry = await service.update_entry(
            session, user, entry_id, transcript=body.transcript, entry_date=body.entry_date
        )
    except service.EntryNotFoundError as exc:
        raise _not_found() from exc
    except service.EntryNotEditableError as exc:
        # 409 Conflict: the request is valid, but the entry's current state doesn't allow it.
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Entry is still being processed and can't be edited yet"
        ) from exc
    except service.FutureEntryDateError as exc:
        raise _future_date() from exc
    return EntryResponse.model_validate(entry)


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_NOT_FOUND)
async def delete_entry(entry_id: uuid.UUID, user: CurrentUser, session: Session) -> None:
    try:
        await service.delete_entry(session, user, entry_id)
    except service.EntryNotFoundError as exc:
        raise _not_found() from exc


@router.post("/{entry_id}/upload-url", responses=_UPLOAD_ERRORS)
async def create_upload_url(
    entry_id: uuid.UUID,
    body: UploadUrlRequest,
    user: CurrentUser,
    session: Session,
    storage: Storage,
    settings: AppSettings,
) -> UploadUrlResponse:
    """Step 2 of an audio entry: get a short-lived URL, then PUT the file to it directly."""
    try:
        upload = await service.create_upload_url(
            session,
            storage,
            user,
            entry_id,
            content_type=body.content_type,
            expires_in=settings.audio_upload_url_expiry_seconds,
        )
    except service.EntryNotFoundError as exc:
        raise _not_found() from exc
    except service.NotAwaitingUploadError as exc:
        raise _not_awaiting_upload() from exc
    except StorageUnavailableError as exc:
        raise _storage_unavailable() from exc
    return UploadUrlResponse(
        url=upload.url,
        headers={"Content-Type": upload.content_type},
        expires_at=upload.expires_at,
    )


@router.post(
    "/{entry_id}/upload-complete",
    responses=_UPLOAD_ERRORS
    | {status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Uploaded file is too large"}},
)
async def complete_upload(
    entry_id: uuid.UUID,
    user: CurrentUser,
    session: Session,
    storage: Storage,
    settings: AppSettings,
) -> EntryResponse:
    """Step 3: tell the API the PUT finished. It checks S3 before believing it."""
    try:
        entry = await service.complete_upload(
            session, storage, user, entry_id, max_bytes=settings.audio_max_upload_bytes
        )
    except service.EntryNotFoundError as exc:
        raise _not_found() from exc
    except service.NotAwaitingUploadError as exc:
        raise _not_awaiting_upload() from exc
    except service.UploadMissingError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "No audio has been uploaded for this entry yet"
        ) from exc
    except service.UploadTooLargeError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Audio file is larger than {settings.audio_max_upload_bytes} bytes; upload a"
            " smaller one",
        ) from exc
    except StorageUnavailableError as exc:
        raise _storage_unavailable() from exc
    return EntryResponse.model_validate(entry)
