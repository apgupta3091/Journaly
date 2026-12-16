"""/api/v1/entries through HTTP, against real Postgres."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx2 import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Entry, EntryStatus, User
from app.schemas.entry import PREVIEW_LENGTH, TRANSCRIPT_MAX_LENGTH
from app.services.entries import Cursor
from tests.conftest import TokenFactory

URL = "/api/v1/entries"
Headers = dict[str, str]


@pytest.fixture
def alice(make_token: TokenFactory) -> Headers:
    return {"Authorization": f"Bearer {make_token(sub='alice')}"}


@pytest.fixture
def bob(make_token: TokenFactory) -> Headers:
    return {"Authorization": f"Bearer {make_token(sub='bob')}"}


async def create(client: AsyncClient, headers: Headers, **body: Any) -> dict[str, Any]:
    body.setdefault("transcript", "Went for a run, then dinner with Sam.")
    response = await client.post(URL, json=body, headers=headers)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


async def set_status(session: AsyncSession, entry_id: str, status: EntryStatus) -> None:
    query = update(Entry).where(Entry.id == uuid.UUID(entry_id)).values(status=status)
    await session.execute(query)


# ---------------------------------------------------------------- auth on every route


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", URL),
        ("GET", URL),
        ("GET", f"{URL}/{uuid.uuid4()}"),
        ("PATCH", f"{URL}/{uuid.uuid4()}"),
        ("DELETE", f"{URL}/{uuid.uuid4()}"),
    ],
)
async def test_every_route_requires_auth(async_client: AsyncClient, method: str, path: str) -> None:
    response = await async_client.request(method, path, json={"transcript": "hi"})

    assert response.status_code == 401


# ---------------------------------------------------------------- create


async def test_create_text_entry(async_client: AsyncClient, alice: Headers) -> None:
    data = await create(async_client, alice, transcript="  Long day.  ")

    assert data["transcript"] == "Long day."  # surrounding whitespace is trimmed
    assert data["source"] == "text"
    assert data["status"] == "transcribed"  # text skips upload and transcription
    assert data["entry_date"] == datetime.now(UTC).date().isoformat()  # test users are UTC
    assert "audio_s3_key" not in data
    assert "user_id" not in data


async def test_entry_date_defaults_to_today_in_users_timezone(
    async_client: AsyncClient, alice: Headers, db_session: AsyncSession
) -> None:
    await async_client.get("/api/v1/me", headers=alice)  # creates alice's user row
    # Kiribati (UTC+14) is always on a later or equal calendar date than UTC.
    await db_session.execute(
        update(User).where(User.cognito_sub == "alice").values(timezone="Pacific/Kiritimati")
    )

    data = await create(async_client, alice)

    assert data["entry_date"] == datetime.now(ZoneInfo("Pacific/Kiritimati")).date().isoformat()


async def test_create_for_an_earlier_day(async_client: AsyncClient, alice: Headers) -> None:
    data = await create(async_client, alice, entry_date="2026-01-15")

    assert data["entry_date"] == "2026-01-15"


async def test_create_rejects_future_date(async_client: AsyncClient, alice: Headers) -> None:
    tomorrow = date.today() + timedelta(days=2)
    response = await async_client.post(
        URL, json={"transcript": "x", "entry_date": tomorrow.isoformat()}, headers=alice
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"transcript": ""},
        {"transcript": "   "},
        {"transcript": "x" * (TRANSCRIPT_MAX_LENGTH + 1)},
        {"transcript": "ok", "unexpected": 1},
    ],
    ids=["missing", "empty", "blank", "too-long", "unknown-field"],
)
async def test_create_validates_body(
    async_client: AsyncClient, alice: Headers, body: dict[str, Any]
) -> None:
    response = await async_client.post(URL, json=body, headers=alice)

    assert response.status_code == 422


# ---------------------------------------------------------------- read


async def test_read_own_entry(async_client: AsyncClient, alice: Headers) -> None:
    created = await create(async_client, alice)

    response = await async_client.get(f"{URL}/{created['id']}", headers=alice)

    assert response.status_code == 200
    assert response.json() == created


async def test_other_users_entry_is_404(
    async_client: AsyncClient, alice: Headers, bob: Headers
) -> None:
    created = await create(async_client, alice)
    path = f"{URL}/{created['id']}"

    # Bob gets the same 404 as for an ID that doesn't exist, for every operation.
    assert (await async_client.get(path, headers=bob)).status_code == 404
    patch = await async_client.patch(path, json={"transcript": "hacked"}, headers=bob)
    assert patch.status_code == 404
    assert (await async_client.delete(path, headers=bob)).status_code == 404
    # Alice's entry is untouched.
    still_there = await async_client.get(path, headers=alice)
    assert still_there.json()["transcript"] == created["transcript"]


async def test_unknown_id_is_404(async_client: AsyncClient, alice: Headers) -> None:
    response = await async_client.get(f"{URL}/{uuid.uuid4()}", headers=alice)

    assert response.status_code == 404
    assert response.json() == {"detail": "Entry not found"}


async def test_malformed_id_is_422(async_client: AsyncClient, alice: Headers) -> None:
    response = await async_client.get(f"{URL}/not-a-uuid", headers=alice)

    assert response.status_code == 422


# ---------------------------------------------------------------- list and pagination


async def test_list_only_shows_own_entries(
    async_client: AsyncClient, alice: Headers, bob: Headers
) -> None:
    mine = await create(async_client, alice)
    await create(async_client, bob)

    response = await async_client.get(URL, headers=alice)

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [mine["id"]]


async def test_list_items_carry_a_preview(async_client: AsyncClient, alice: Headers) -> None:
    await create(async_client, alice, transcript="a" * (PREVIEW_LENGTH + 50))

    item = (await async_client.get(URL, headers=alice)).json()["items"][0]

    assert item["preview"] == "a" * PREVIEW_LENGTH
    assert "transcript" not in item


async def test_pagination_walks_every_entry_once_newest_first(
    async_client: AsyncClient, alice: Headers
) -> None:
    # Several entries share a date (and, in this single test transaction, a created_at),
    # so the id tie-breaker in the cursor matters.
    dates = ["2026-03-01", "2026-03-03", "2026-03-03", "2026-03-02", "2026-03-03", "2026-03-01"]
    created = [await create(async_client, alice, entry_date=d) for d in dates]

    seen: list[dict[str, Any]] = []
    cursor: str | None = None
    pages = 0
    while True:
        params: dict[str, Any] = {"limit": 2} | ({"cursor": cursor} if cursor else {})
        body = (await async_client.get(URL, params=params, headers=alice)).json()
        seen += body["items"]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break

    assert pages == 3
    assert sorted(item["id"] for item in seen) == sorted(entry["id"] for entry in created)
    sort_keys = [(item["entry_date"], item["created_at"], item["id"]) for item in seen]
    assert sort_keys == sorted(sort_keys, reverse=True)


async def test_last_page_has_no_cursor(async_client: AsyncClient, alice: Headers) -> None:
    await create(async_client, alice)

    body = (await async_client.get(URL, params={"limit": 1}, headers=alice)).json()

    assert len(body["items"]) == 1
    assert body["next_cursor"] is None


async def test_empty_list(async_client: AsyncClient, alice: Headers) -> None:
    body = (await async_client.get(URL, headers=alice)).json()

    assert body == {"items": [], "next_cursor": None}


@pytest.mark.parametrize("cursor", ["garbage!", "e30", "bm90IGpzb24"])  # "e30" is "{}"
async def test_invalid_cursor_is_400(
    async_client: AsyncClient, alice: Headers, cursor: str
) -> None:
    response = await async_client.get(URL, params={"cursor": cursor}, headers=alice)

    assert response.status_code == 400


@pytest.mark.parametrize("limit", [0, 51])
async def test_limit_is_bounded(async_client: AsyncClient, alice: Headers, limit: int) -> None:
    response = await async_client.get(URL, params={"limit": limit}, headers=alice)

    assert response.status_code == 422


# ---------------------------------------------------------------- update


async def test_patch_transcript_and_date(async_client: AsyncClient, alice: Headers) -> None:
    created = await create(async_client, alice)

    response = await async_client.patch(
        f"{URL}/{created['id']}",
        json={"transcript": "Edited.", "entry_date": "2026-02-01"},
        headers=alice,
    )

    assert response.status_code == 200
    data = response.json()
    assert data["transcript"] == "Edited."
    assert data["entry_date"] == "2026-02-01"


async def test_patch_only_changes_sent_fields(async_client: AsyncClient, alice: Headers) -> None:
    created = await create(async_client, alice, entry_date="2026-02-01")

    response = await async_client.patch(
        f"{URL}/{created['id']}", json={"transcript": "New text"}, headers=alice
    )

    assert response.json()["entry_date"] == "2026-02-01"


async def test_editing_an_analyzed_entry_queues_it_for_reanalysis(
    async_client: AsyncClient, alice: Headers, db_session: AsyncSession
) -> None:
    created = await create(async_client, alice)
    await set_status(db_session, created["id"], EntryStatus.ANALYZED)

    response = await async_client.patch(
        f"{URL}/{created['id']}", json={"transcript": "Changed my mind."}, headers=alice
    )

    assert response.json()["status"] == "transcribed"


async def test_cannot_edit_transcript_while_processing(
    async_client: AsyncClient, alice: Headers, db_session: AsyncSession
) -> None:
    created = await create(async_client, alice)
    await set_status(db_session, created["id"], EntryStatus.TRANSCRIBING)

    response = await async_client.patch(
        f"{URL}/{created['id']}", json={"transcript": "Too early."}, headers=alice
    )

    assert response.status_code == 409


async def test_patch_rejects_future_date(async_client: AsyncClient, alice: Headers) -> None:
    created = await create(async_client, alice)
    future = (date.today() + timedelta(days=2)).isoformat()

    response = await async_client.patch(
        f"{URL}/{created['id']}", json={"entry_date": future}, headers=alice
    )

    assert response.status_code == 422


# ---------------------------------------------------------------- delete


async def test_delete_entry(async_client: AsyncClient, alice: Headers) -> None:
    created = await create(async_client, alice)
    path = f"{URL}/{created['id']}"

    response = await async_client.delete(path, headers=alice)

    assert response.status_code == 204
    assert (await async_client.get(path, headers=alice)).status_code == 404


# ---------------------------------------------------------------- cursor encoding


def test_cursor_round_trip_keeps_microseconds() -> None:
    cursor = Cursor(
        entry_date=date(2026, 3, 3),
        created_at=datetime(2026, 3, 3, 12, 0, 0, 123456, tzinfo=UTC),
        id=uuid.uuid4(),
    )

    assert Cursor.decode(cursor.encode()) == cursor
