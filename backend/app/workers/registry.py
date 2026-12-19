"""Maps a message ``type`` to its Pydantic model and async handler.

Pydantic has "discriminated unions" for the same job: parse a union of models and let the
``type`` field pick one. A registry does the same lookup but lets each message type add
itself in one place (its handler module), and it gives a clear error for an unknown type.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.workers.messages import WorkerMessage

type Handler[M: WorkerMessage] = Callable[[M, AsyncSession], Awaitable[None]]


class InvalidMessageError(Exception):
    """The body isn't a message we can handle. ``code`` is short and safe to log."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _Envelope(BaseModel):
    # Just enough to find the right model; everything else is checked by that model.
    type: str


@dataclass(frozen=True)
class _Registration:
    message_cls: type[WorkerMessage]
    # Any: each handler takes its own message subclass. register() checks the pairing.
    handler: Handler[Any]


class HandlerRegistry:
    def __init__(self) -> None:
        self._by_type: dict[str, _Registration] = {}

    def register[M: WorkerMessage](
        self, message_cls: type[M]
    ) -> Callable[[Handler[M]], Handler[M]]:
        """Decorator: put ``@registry.register(PingMessage)`` above the async handler."""
        message_type = message_cls.model_fields["type"].default
        if not isinstance(message_type, str):
            raise TypeError(f"{message_cls.__name__} needs a default for its `type` field")

        def decorator(handler: Handler[M]) -> Handler[M]:
            if message_type in self._by_type:
                raise ValueError(f"A handler for {message_type!r} is already registered")
            self._by_type[message_type] = _Registration(message_cls, handler)
            return handler

        return decorator

    @property
    def message_types(self) -> frozenset[str]:
        return frozenset(self._by_type)

    def parse(self, body: str) -> WorkerMessage:
        """Turn a raw queue body into its typed message, or raise InvalidMessageError.

        ``from None`` drops the ValidationError from the traceback: its text includes the
        input values, which could be personal data, and tracebacks end up in logs.
        """
        try:
            envelope = _Envelope.model_validate_json(body)
        except ValidationError:
            raise InvalidMessageError("malformed_message") from None
        registration = self._by_type.get(envelope.type)
        if registration is None:
            raise InvalidMessageError("unknown_message_type")
        try:
            return registration.message_cls.model_validate_json(body)
        except ValidationError:
            raise InvalidMessageError("invalid_message") from None

    async def dispatch(self, message: WorkerMessage, session: AsyncSession) -> None:
        await self._by_type[message.type].handler(message, session)
