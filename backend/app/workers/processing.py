"""Process a batch of queue messages, one transaction per message.

The result is the list of messages that failed. SQS then retries only those (Lambda reports
them as ``batchItemFailures``; the local runner doesn't delete them), instead of redelivering
the whole batch because one message was bad.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ProcessedMessage
from app.workers.messages import WorkerMessage
from app.workers.registry import HandlerRegistry, InvalidMessageError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class QueueRecord:
    # SQS's ID for this message. Used to report failures and in logs, never for idempotency.
    message_id: str
    body: str


async def claim(session: AsyncSession, message: WorkerMessage) -> bool:
    """Record ``message`` as processed. False if it already was (a duplicate delivery).

    ON CONFLICT DO NOTHING makes this one atomic statement, so two workers handling copies
    at the same moment can't both win: the second waits on the first's row lock, then sees
    the conflict (or, if the first rolled back, claims it itself).
    """
    statement = (
        insert(ProcessedMessage)
        .values(message_type=message.type, idempotency_key=message.idempotency_key)
        .on_conflict_do_nothing()
        .returning(ProcessedMessage.idempotency_key)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None


async def process_record(
    record: QueueRecord,
    sessionmaker: async_sessionmaker[AsyncSession],
    registry: HandlerRegistry,
) -> bool:
    """True if the message is done (handled, or a duplicate); False to have SQS retry it.

    Logs carry the SQS message ID, the type and short codes only, never the body.
    """
    try:
        message = registry.parse(record.body)
    except InvalidMessageError as exc:
        # A "poison" message. Retrying usually won't fix it, but we still report a failure
        # rather than silently dropping it: after a few receives SQS moves it to the DLQ,
        # where it can be inspected. (An unknown type can also mean the producer was deployed
        # before this worker; then a later retry does succeed.)
        logger.error("Rejected message %s: %s", record.message_id, exc.code)
        return False

    try:
        async with sessionmaker() as session, session.begin():
            if not await claim(session, message):
                logger.info("Skipped duplicate %s message %s", message.type, record.message_id)
                return True
            await registry.dispatch(message, session)
    # Catch everything: one failing message must not stop the rest of the batch. Leaving
    # session.begin() via the exception rolled back the claim too, so the retry runs fully.
    except Exception as exc:
        logger.error(
            "Handler for %s failed on message %s: %s",
            message.type,
            record.message_id,
            type(exc).__name__,
        )
        return False

    logger.info("Processed %s message %s", message.type, record.message_id)
    return True


async def process_batch(
    records: Sequence[QueueRecord],
    sessionmaker: async_sessionmaker[AsyncSession],
    registry: HandlerRegistry,
) -> list[str]:
    """Process records in order and return the message IDs that failed."""
    failed: list[str] = []
    for record in records:
        if not await process_record(record, sessionmaker, registry):
            failed.append(record.message_id)
    return failed
