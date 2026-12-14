import uuid
from datetime import date

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Entry, EntrySource, EntryStatus, User


def make_user(**overrides: str) -> User:
    fields = {"cognito_sub": f"sub-{uuid.uuid4()}", "email": "ana@example.com"} | overrides
    return User(**fields)


async def test_user_defaults_are_filled_in(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add(user)
    await db_session.flush()
    await db_session.refresh(user)

    assert isinstance(user.id, uuid.UUID)
    assert user.timezone == "UTC"
    assert user.created_at is not None
    assert user.updated_at is not None


async def test_cognito_sub_must_be_unique(db_session: AsyncSession) -> None:
    db_session.add(make_user(cognito_sub="same-sub"))
    await db_session.flush()

    db_session.add(make_user(cognito_sub="same-sub"))
    with pytest.raises(IntegrityError, match="uq_users_cognito_sub"):
        await db_session.flush()


async def test_entry_round_trip(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add(user)
    await db_session.flush()

    entry = Entry(
        user_id=user.id,
        entry_date=date(2026, 12, 14),
        source=EntrySource.TEXT,
        status=EntryStatus.TRANSCRIBED,
        transcript="Went for a run, then dinner with Sam.",
    )
    db_session.add(entry)
    await db_session.flush()

    loaded = await db_session.scalar(select(Entry).where(Entry.user_id == user.id))
    assert loaded is not None
    assert loaded.status is EntryStatus.TRANSCRIBED
    assert loaded.source is EntrySource.TEXT
    assert loaded.entry_date == date(2026, 12, 14)


async def test_database_rejects_unknown_status(db_session: AsyncSession) -> None:
    """The CHECK constraint guards the column even when code bypasses the Python enum."""
    user = make_user()
    db_session.add(user)
    await db_session.flush()

    # Raw SQL skips SQLAlchemy's own enum validation, so the database is the last line.
    insert = text(
        "INSERT INTO entries (id, user_id, entry_date, source, status) "
        "VALUES (:id, :user_id, :entry_date, 'text', 'bogus')"
    )
    with pytest.raises(IntegrityError, match="ck_entries_entrystatus"):
        await db_session.execute(
            insert, {"id": uuid.uuid4(), "user_id": user.id, "entry_date": date(2026, 12, 14)}
        )


async def test_deleting_user_deletes_their_entries(db_session: AsyncSession) -> None:
    user = make_user()
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        Entry(
            user_id=user.id,
            entry_date=date(2026, 12, 14),
            source=EntrySource.AUDIO,
            status=EntryStatus.PENDING_UPLOAD,
        )
    )
    await db_session.flush()

    await db_session.delete(user)
    await db_session.flush()

    remaining = await db_session.scalars(select(Entry).where(Entry.user_id == user.id))
    assert remaining.all() == []
