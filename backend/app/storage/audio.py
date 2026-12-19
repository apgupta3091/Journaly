"""Audio files in S3: presigned upload URLs and "did the upload arrive?" checks.

Why presigned URLs? The phone uploads the audio straight to S3 instead of streaming it
through our API. A 10-minute recording is several megabytes; sending it via ECS would tie up
API workers and cost bandwidth twice. The API signs a short-lived URL that allows exactly one
operation (PUT to one key, with one content type), and S3 checks that signature itself.

This module is the only place that talks to S3 (app/workers/sqs.py does the same for SQS),
so the rest of the app (and the tests) deal with a small interface instead of the whole S3 API.
"""

import asyncio
import logging
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException, Request, status

from app.core.config import Settings

if TYPE_CHECKING:
    # Type stubs are a dev dependency, so only import them for mypy, never at runtime.
    from mypy_boto3_s3 import S3Client

logger = logging.getLogger(__name__)

# S3 answers a HEAD for a missing object with a bare "404" (a HEAD response has no body to
# carry a nicer error code). The other two show up from some S3-compatible servers.
_NOT_FOUND_CODES = frozenset({"404", "NoSuchKey", "NotFound"})


class StorageUnavailableError(Exception):
    """S3 failed or couldn't be reached. Our dependency is down, not the client's fault."""


def build_s3_client(settings: Settings) -> "S3Client":
    return boto3.client(
        "s3",
        region_name=settings.aws_region,
        # Only set for LocalStack. The Settings validator refuses it in dev/prod.
        endpoint_url=settings.s3_endpoint_url,
        config=Config(
            # SigV4 is required in newer regions, and it signs the Content-Type header too,
            # so the uploader can't swap in a different file type than the one we approved.
            signature_version="s3v4",
            # Fail fast instead of holding a request open if S3 is slow or unreachable.
            connect_timeout=5,
            read_timeout=10,
            retries={"mode": "standard", "max_attempts": 3},
        ),
    )


class AudioStorage:
    def __init__(self, client: "S3Client", bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def presigned_put_url(self, key: str, content_type: str, expires_in: int) -> str:
        """A URL that lets the holder PUT one object at ``key`` until it expires.

        Signing happens locally with our credentials (no network call), so it's fine to
        call this synchronously from async code.
        """
        try:
            return self._client.generate_presigned_url(
                "put_object",
                Params={"Bucket": self._bucket, "Key": key, "ContentType": content_type},
                ExpiresIn=expires_in,
                HttpMethod="PUT",
            )
        except (BotoCoreError, ClientError) as exc:  # e.g. no credentials found
            logger.error("Couldn't presign S3 upload: %s", type(exc).__name__)
            raise StorageUnavailableError from exc

    async def object_size(self, key: str) -> int | None:
        """Size in bytes of the object at ``key``, or None if nothing was uploaded there."""
        try:
            # boto3 is synchronous: head_object blocks while it waits for S3. Calling it
            # directly would freeze the event loop, stalling every other request this
            # process is serving. to_thread runs it on a worker thread and awaits the result.
            response = await asyncio.to_thread(
                self._client.head_object, Bucket=self._bucket, Key=key
            )
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in _NOT_FOUND_CODES:
                return None
            # Log the error code only: no keys or object contents.
            logger.error("S3 head_object failed: %s", code or "unknown")
            raise StorageUnavailableError from exc
        except BotoCoreError as exc:  # connection errors, timeouts, missing credentials
            logger.error("S3 head_object failed: %s", type(exc).__name__)
            raise StorageUnavailableError from exc
        return response["ContentLength"]

    async def delete(self, key: str) -> None:
        try:
            await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            logger.error("S3 delete_object failed: %s", type(exc).__name__)
            raise StorageUnavailableError from exc


def build_audio_storage(settings: Settings) -> AudioStorage | None:
    """Called once at startup. None when no bucket is configured (allowed locally only;
    the Settings validator requires a bucket in dev/prod), so the API still boots without
    AWS for work that doesn't touch audio."""
    if settings.audio_bucket is None:
        return None
    # Creating the client makes no network calls; credentials are looked up on first use.
    return AudioStorage(build_s3_client(settings), settings.audio_bucket)


def get_audio_storage(request: Request) -> AudioStorage:
    """FastAPI dependency. Tests override it with storage backed by moto."""
    storage: AudioStorage | None = request.app.state.audio_storage
    if storage is None:
        logger.error("Audio upload requested but JOURNALY_AUDIO_BUCKET is not set")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Audio uploads are temporarily unavailable"
        )
    return storage
