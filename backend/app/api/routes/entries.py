"""Journal entries: create, list, read, edit, delete.

Routes stay thin: parse the request, call the service, and translate service errors into
HTTP status codes. The rules themselves live in app/services/entries.py.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import CurrentUser
from app.db.session import get_db_session
from app.models import Entry
from app.schemas.entry import (
    PREVIEW_LENGTH,
    EntryCreate,
    EntryListItem,
    EntryPage,
    EntryResponse,
    EntryUpdate,
)
from app.services import entries as service

router = APIRouter(tags=["entries"])

Session = Annotated[AsyncSession, Depends(get_db_session)]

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
