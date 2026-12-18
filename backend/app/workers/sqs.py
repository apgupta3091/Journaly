"""SQS access for the local worker and (from PR 13) producers. The only module that calls
boto3 for SQS, mirroring app/storage/audio.py for S3.

On AWS the Lambda workers never call this: Lambda receives and deletes messages for them.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import Settings
from app.workers.messages import WorkerMessage

if TYPE_CHECKING:
    from mypy_boto3_sqs import SQSClient

logger = logging.getLogger(__name__)

# Long polling: SQS holds the request open until a message arrives or this many seconds pass
# (20 is the maximum). Far fewer empty responses, and cheaper, than polling in a tight loop.
LONG_POLL_SECONDS = 20


class QueueUnavailableError(Exception):
    """SQS failed or couldn't be reached."""


@dataclass(frozen=True)
class ReceivedMessage:
    message_id: str
    # Proof we received this copy; needed to delete it. Changes on every receive.
    receipt_handle: str
    body: str


def build_sqs_client(settings: Settings) -> "SQSClient":
    return boto3.client(
        "sqs",
        region_name=settings.aws_region,
        # Only set for LocalStack. The Settings validator refuses it in dev/prod.
        endpoint_url=settings.sqs_endpoint_url,
        config=Config(
            connect_timeout=5,
            # Must outlast a long poll, or every empty poll would end as a timeout error.
            read_timeout=LONG_POLL_SECONDS + 5,
            retries={"mode": "standard", "max_attempts": 3},
        ),
    )


class SqsQueue:
    def __init__(self, client: "SQSClient", queue_url: str) -> None:
        self._client = client
        self._queue_url = queue_url

    async def send(self, message: WorkerMessage) -> str:
        try:
            response = await asyncio.to_thread(
                self._client.send_message,
                QueueUrl=self._queue_url,
                MessageBody=message.model_dump_json(),
            )
        except (BotoCoreError, ClientError) as exc:
            logger.error("SQS send_message failed: %s", type(exc).__name__)
            raise QueueUnavailableError from exc
        return response["MessageId"]

    async def receive(self, wait_seconds: int = LONG_POLL_SECONDS) -> list[ReceivedMessage]:
        try:
            # Blocking boto3 call (up to wait_seconds): run it off the event loop.
            response = await asyncio.to_thread(
                self._client.receive_message,
                QueueUrl=self._queue_url,
                MaxNumberOfMessages=10,  # the SQS maximum, same as Lambda's default batch
                WaitTimeSeconds=wait_seconds,
            )
        except (BotoCoreError, ClientError) as exc:
            logger.error("SQS receive_message failed: %s", type(exc).__name__)
            raise QueueUnavailableError from exc
        return [
            ReceivedMessage(m["MessageId"], m["ReceiptHandle"], m["Body"])
            for m in response.get("Messages", [])
        ]

    async def delete(self, messages: Sequence[ReceivedMessage]) -> None:
        """Delete finished messages. Anything not deleted reappears after the queue's
        visibility timeout and is received again: that is how SQS retries."""
        if not messages:
            return
        try:
            response = await asyncio.to_thread(
                self._client.delete_message_batch,
                QueueUrl=self._queue_url,
                Entries=[
                    {"Id": str(i), "ReceiptHandle": m.receipt_handle}
                    for i, m in enumerate(messages)
                ],
            )
        except (BotoCoreError, ClientError) as exc:
            logger.error("SQS delete_message_batch failed: %s", type(exc).__name__)
            raise QueueUnavailableError from exc
        # A failed delete only means a redelivery, which idempotency already handles.
        if response.get("Failed"):
            logger.warning("SQS couldn't delete %d message(s)", len(response["Failed"]))
