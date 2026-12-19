"""Run the workers locally against a real or LocalStack SQS queue: ``make worker``.

It mimics what Lambda does on AWS: receive a batch, process it with the same registry and
code, then delete only the messages that succeeded. Failed ones become visible again after
the queue's visibility timeout and are retried, and with a redrive policy end up in the DLQ.
"""

import asyncio
import contextlib
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.db.session import create_engine, create_sessionmaker
from app.workers.handlers import registry
from app.workers.processing import QueueRecord, process_batch
from app.workers.registry import HandlerRegistry
from app.workers.sqs import LONG_POLL_SECONDS, QueueUnavailableError, SqsQueue, build_sqs_client

logger = logging.getLogger(__name__)

# After an SQS error, wait before polling again instead of spinning on a dead endpoint.
ERROR_BACKOFF_SECONDS = 5


async def run_once(
    queue: SqsQueue,
    sessionmaker: async_sessionmaker[AsyncSession],
    registry: HandlerRegistry,
    wait_seconds: int = LONG_POLL_SECONDS,
) -> int:
    """Receive and process one batch. Returns how many messages were received."""
    received = await queue.receive(wait_seconds)
    records = [QueueRecord(m.message_id, m.body) for m in received]
    failed = set(await process_batch(records, sessionmaker, registry))
    await queue.delete([m for m in received if m.message_id not in failed])
    return len(received)


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level)
    if not settings.worker_queue_url:
        raise SystemExit("Set JOURNALY_WORKER_QUEUE_URL to the queue to poll (see .env.example)")

    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    queue = SqsQueue(build_sqs_client(settings), settings.worker_queue_url)
    logger.info("Worker polling for %s", ", ".join(sorted(registry.message_types)))
    try:
        while True:
            try:
                await run_once(queue, sessionmaker, registry)
            except QueueUnavailableError:
                await asyncio.sleep(ERROR_BACKOFF_SECONDS)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    # Ctrl-C stops the worker. A message mid-processing is simply not deleted, so SQS
    # delivers it again later.
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
