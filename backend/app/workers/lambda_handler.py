"""AWS Lambda entrypoint for SQS-triggered workers: ``app.workers.lambda_handler.handler``.

Lambda polls the queue for us and calls ``handler`` with a batch of up to 10 records. We
return the IDs of the records that failed as ``batchItemFailures``. With the event source
mapping's ``ReportBatchItemFailures`` setting on (Terraform, PR 13), Lambda deletes the
rest and only the failed ones go back on the queue to be retried, and eventually to the DLQ.
If ``handler`` raises instead, the whole batch is retried, so we only let that happen when
nothing could have succeeded (e.g. bad configuration).
"""

import asyncio
import logging
from functools import cache
from typing import Any, TypedDict

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.db.session import create_engine, create_sessionmaker
from app.workers.handlers import registry
from app.workers.processing import QueueRecord, process_batch
from app.workers.registry import HandlerRegistry


class BatchItemFailure(TypedDict):
    itemIdentifier: str


class BatchResponse(TypedDict):
    batchItemFailures: list[BatchItemFailure]


async def handle_sqs_event(
    event: dict[str, Any],
    sessionmaker: async_sessionmaker[AsyncSession],
    registry: HandlerRegistry,
) -> BatchResponse:
    records = [QueueRecord(r["messageId"], r["body"]) for r in event.get("Records", [])]
    failed = await process_batch(records, sessionmaker, registry)
    return {"batchItemFailures": [{"itemIdentifier": message_id} for message_id in failed]}


# A Lambda "execution environment" handles many invocations in a row. Module-level state
# survives between them, so we keep one event loop and one DB connection pool for its whole
# life instead of reconnecting to Postgres on every batch. (asyncio.run() would create a new
# loop each time, and pooled asyncpg connections can't move between loops.)
_runner = asyncio.Runner()


@cache
def _sessionmaker() -> async_sessionmaker[AsyncSession]:
    # Runs on the first invocation, not at import, so importing this module (e.g. in tests)
    # doesn't need a full configuration.
    settings = get_settings()
    # Lambda's Python runtime already attaches a log handler; we only set the level.
    logging.getLogger().setLevel(settings.log_level)
    return create_sessionmaker(create_engine(settings))


def handler(event: dict[str, Any], context: object) -> BatchResponse:
    return _runner.run(handle_sqs_event(event, _sessionmaker(), registry))
