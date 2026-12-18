"""The app's handlers, registered on the one registry both Lambda and `make worker` use.

A handler gets the parsed message and a session that is already inside a transaction. It
must not commit: the caller commits the handler's work together with the idempotency
record, so they succeed or fail as one. Raise to fail the message (SQS will retry it).
"""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.workers.messages import PingMessage
from app.workers.registry import HandlerRegistry

logger = logging.getLogger(__name__)

registry = HandlerRegistry()


@registry.register(PingMessage)
async def handle_ping(message: PingMessage, session: AsyncSession) -> None:
    # Deliberately does nothing. Its idempotency row still proves the DB path works.
    logger.info("pong")
