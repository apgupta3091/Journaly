"""Audio entries: create, presigned upload URL, upload-complete. S3 is moto, in memory."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, get_args
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Entry, EntryStatus
from app.schemas.entry import AUDIO_CONTENT_TYPES, AudioContentType
from app.storage.audio import AudioStorage, StorageUnavailableError, get_audio_storage
from tests.conftest import TEST_BUCKET, TokenFactory
from tests.test_entries_api import create, set_status

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

URL = "/api/v1/entries"
Headers = dict[str, str]


@pytest.fixture
def alice(make_token: TokenFactory) -> Headers:
    return {"Authorization": f"Bearer {make_token(sub='alice')}"}


@pytest.fixture
def bob(make_token: TokenFactory) -> Headers:
    return {"Authorization": f"Bearer {make_token(sub='bob')}"}


async def create_audio(client: AsyncClient, headers: Headers) -> dict[str, Any]:
    response = await client.post(URL, json={"source": "audio"}, headers=headers)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


async def upload_url(
    client: AsyncClient, headers: Headers, entry_id: str, content_type: str = "audio/mp4"
) -> Any:
    return await client.post(
        f"{URL}/{entry_id}/upload-url", json={"content_type": content_type}, headers=headers
    )


async def stored_key(session: AsyncSession, entry_id: str) -> str:
    key = await session.scalar(select(Entry.audio_s3_key).where(Entry.id == uuid.UUID(entry_id)))
    assert key is not None
    return key


# ---------------------------------------------------------------- auth on every new route


@pytest.mark.parametrize("step", ["upload-url", "upload-complete"])
async def test_upload_routes_require_auth(async_client: AsyncClient, step: str) -> None:
    response = await async_client.post(
        f"{URL}/{uuid.uuid4()}/{step}", json={"content_type": "audio/mp4"}
    )

    assert response.status_code == 401


# ---------------------------------------------------------------- create


async def test_create_audio_entry(async_client: AsyncClient, alice: Headers) -> None:
    data = await create_audio(async_client, alice)

    assert data["source"] == "audio"
    assert data["status"] == "pending_upload"
    assert data["transcript"] is None
    assert "audio_s3_key" not in data


async def test_audio_entry_rejects_transcript(async_client: AsyncClient, alice: Headers) -> None:
    body = {"source": "audio", "transcript": "typed text"}

    response = await async_client.post(URL, json=body, headers=alice)

    assert response.status_code == 422


async def test_unknown_source_rejected(async_client: AsyncClient, alice: Headers) -> None:
    response = await async_client.post(URL, json={"source": "video"}, headers=alice)

    assert response.status_code == 422


async def test_text_entry_with_explicit_source(async_client: AsyncClient, alice: Headers) -> None:
    data = await create(async_client, alice, source="text")

    assert data["status"] == "transcribed"


# ---------------------------------------------------------------- upload-url


async def test_upload_url_for_owner(
    async_client: AsyncClient, alice: Headers, db_session: AsyncSession
) -> None:
    entry = await create_audio(async_client, alice)
    before = datetime.now(UTC)

    response = await upload_url(async_client, alice, entry["id"])

    assert response.status_code == 200, response.text
    data = response.json()
    key = await stored_key(db_session, entry["id"])
    # Server-chosen key: grouped by our internal user ID, named after the entry.
    assert key.startswith("audio/") and key.endswith(f"/{entry['id']}.m4a")
    url = urlparse(data["url"])
    assert TEST_BUCKET in url.netloc + url.path
    assert url.path.endswith(key)
    query = parse_qs(url.query)
    assert query["X-Amz-Expires"] == ["900"]
    assert "content-type" in query["X-Amz-SignedHeaders"][0]  # type is part of the signature
    assert data["method"] == "PUT"
    assert data["headers"] == {"Content-Type": "audio/mp4"}
    expires_at = datetime.fromisoformat(data["expires_at"])
    assert before + timedelta(seconds=890) < expires_at <= before + timedelta(seconds=910)
    assert "audio_s3_key" not in data


async def test_upload_url_can_be_requested_again(
    async_client: AsyncClient, alice: Headers, db_session: AsyncSession
) -> None:
    entry = await create_audio(async_client, alice)
    await upload_url(async_client, alice, entry["id"], "audio/mp4")

    response = await upload_url(async_client, alice, entry["id"], "audio/mpeg")

    assert response.status_code == 200
    assert (await stored_key(db_session, entry["id"])).endswith(".mp3")


async def test_upload_url_other_user_gets_404(
    async_client: AsyncClient, alice: Headers, bob: Headers
) -> None:
    entry = await create_audio(async_client, alice)

    response = await upload_url(async_client, bob, entry["id"])

    assert response.status_code == 404


async def test_upload_url_unknown_entry_404(async_client: AsyncClient, alice: Headers) -> None:
    response = await upload_url(async_client, alice, str(uuid.uuid4()))

    assert response.status_code == 404


async def test_upload_url_for_text_entry_409(async_client: AsyncClient, alice: Headers) -> None:
    entry = await create(async_client, alice)

    response = await upload_url(async_client, alice, entry["id"])

    assert response.status_code == 409


async def test_upload_url_after_upload_409(
    async_client: AsyncClient, alice: Headers, db_session: AsyncSession
) -> None:
    entry = await create_audio(async_client, alice)
    await set_status(db_session, entry["id"], EntryStatus.UPLOADED)

    response = await upload_url(async_client, alice, entry["id"])

    assert response.status_code == 409


@pytest.mark.parametrize("content_type", ["video/mp4", "text/html", "audio/flac", ""])
async def test_upload_url_rejects_other_content_types(
    async_client: AsyncClient, alice: Headers, content_type: str
) -> None:
    entry = await create_audio(async_client, alice)

    response = await upload_url(async_client, alice, entry["id"], content_type)

    assert response.status_code == 422


def test_content_type_allowlist_matches_extensions() -> None:
    # The request schema and the key-naming map must list the same types.
    assert set(get_args(AudioContentType)) == set(AUDIO_CONTENT_TYPES)


# ---------------------------------------------------------------- upload-complete


async def test_upload_complete_moves_to_uploaded(
    async_client: AsyncClient, alice: Headers, db_session: AsyncSession, s3_client: "S3Client"
) -> None:
    entry = await create_audio(async_client, alice)
    await upload_url(async_client, alice, entry["id"])
    key = await stored_key(db_session, entry["id"])
    # Stand-in for the phone's PUT to the presigned URL.
    s3_client.put_object(Bucket=TEST_BUCKET, Key=key, Body=b"fake audio", ContentType="audio/mp4")

    response = await async_client.post(f"{URL}/{entry['id']}/upload-complete", headers=alice)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "uploaded"
    # A retry after a dropped response gets the same answer, not an error.
    retry = await async_client.post(f"{URL}/{entry['id']}/upload-complete", headers=alice)
    assert retry.status_code == 200
    assert retry.json()["status"] == "uploaded"


async def test_upload_complete_when_object_missing_409(
    async_client: AsyncClient, alice: Headers
) -> None:
    entry = await create_audio(async_client, alice)
    await upload_url(async_client, alice, entry["id"])

    response = await async_client.post(f"{URL}/{entry['id']}/upload-complete", headers=alice)

    assert response.status_code == 409
    read = await async_client.get(f"{URL}/{entry['id']}", headers=alice)
    assert read.json()["status"] == "pending_upload"


async def test_upload_complete_before_upload_url_409(
    async_client: AsyncClient, alice: Headers
) -> None:
    entry = await create_audio(async_client, alice)

    response = await async_client.post(f"{URL}/{entry['id']}/upload-complete", headers=alice)

    assert response.status_code == 409


async def test_upload_complete_too_large_deletes_file(
    async_client: AsyncClient,
    alice: Headers,
    db_session: AsyncSession,
    s3_client: "S3Client",
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # async_client's app reads this same Settings object, so lowering the cap here applies.
    monkeypatch.setattr(settings, "audio_max_upload_bytes", 1024)
    entry = await create_audio(async_client, alice)
    await upload_url(async_client, alice, entry["id"])
    key = await stored_key(db_session, entry["id"])
    s3_client.put_object(Bucket=TEST_BUCKET, Key=key, Body=b"x" * 2048)

    response = await async_client.post(f"{URL}/{entry['id']}/upload-complete", headers=alice)

    assert response.status_code == 422
    listing = s3_client.list_objects_v2(Bucket=TEST_BUCKET, Prefix=key)
    assert listing.get("KeyCount") == 0  # the oversized file is gone
    read = await async_client.get(f"{URL}/{entry['id']}", headers=alice)
    assert read.json()["status"] == "pending_upload"  # free to upload a smaller file


async def test_upload_complete_other_user_gets_404(
    async_client: AsyncClient,
    alice: Headers,
    bob: Headers,
    db_session: AsyncSession,
    s3_client: "S3Client",
) -> None:
    entry = await create_audio(async_client, alice)
    await upload_url(async_client, alice, entry["id"])
    s3_client.put_object(
        Bucket=TEST_BUCKET, Key=await stored_key(db_session, entry["id"]), Body=b"audio"
    )

    response = await async_client.post(f"{URL}/{entry['id']}/upload-complete", headers=bob)

    assert response.status_code == 404
    read = await async_client.get(f"{URL}/{entry['id']}", headers=alice)
    assert read.json()["status"] == "pending_upload"


async def test_upload_complete_for_text_entry_409(
    async_client: AsyncClient, alice: Headers
) -> None:
    entry = await create(async_client, alice)

    response = await async_client.post(f"{URL}/{entry['id']}/upload-complete", headers=alice)

    assert response.status_code == 409


async def test_upload_complete_for_failed_entry_409(
    async_client: AsyncClient, alice: Headers, db_session: AsyncSession
) -> None:
    entry = await create_audio(async_client, alice)
    await set_status(db_session, entry["id"], EntryStatus.FAILED)

    response = await async_client.post(f"{URL}/{entry['id']}/upload-complete", headers=alice)

    assert response.status_code == 409


# ---------------------------------------------------------------- S3 outages


class BrokenStorage(AudioStorage):
    """Behaves like S3 being down: every call fails the way the real wrapper reports it."""

    def __init__(self) -> None:
        pass

    def presigned_put_url(self, key: str, content_type: str, expires_in: int) -> str:
        raise StorageUnavailableError

    async def object_size(self, key: str) -> int | None:
        raise StorageUnavailableError


@pytest.mark.parametrize("step", ["upload-url", "upload-complete"])
async def test_storage_outage_is_503(
    async_client: AsyncClient, api_app: FastAPI, alice: Headers, step: str
) -> None:
    entry = await create_audio(async_client, alice)
    if step == "upload-complete":
        await upload_url(async_client, alice, entry["id"])
    api_app.dependency_overrides[get_audio_storage] = BrokenStorage

    response = await async_client.post(
        f"{URL}/{entry['id']}/{step}", json={"content_type": "audio/mp4"}, headers=alice
    )

    assert response.status_code == 503
    assert response.json() == {"detail": "Audio storage is temporarily unavailable"}


async def test_storage_wrapper_reports_s3_errors(audio_storage: AudioStorage) -> None:
    # A bucket that doesn't exist makes S3 answer with an error other than "no such key".
    broken = AudioStorage(audio_storage._client, "no-such-bucket")

    with pytest.raises(StorageUnavailableError):
        await broken.delete("audio/x.m4a")
    assert await audio_storage.object_size("audio/missing.m4a") is None
