"""Typed queue messages. Every message body is JSON with at least:

    {"type": "ping", "version": 1, "idempotency_key": "..."}

- ``type`` picks the model and handler (see registry.py).
- ``version`` lets a message's shape change safely. Adding an optional field is fine as is
  (unknown fields are ignored, so old workers tolerate new producers). A breaking change
  bumps the version, and workers accept both versions until the old messages have drained.
- ``idempotency_key`` names the piece of work, chosen by the producer (e.g. the entry ID for
  "transcribe this entry"). Two messages with the same key mean the same work, so the worker
  does it once. SQS's own message ID can't serve: a producer that retries a send creates a
  second message with a new ID.

Never put journal content in a message. Send IDs and let the worker load the data, so
transcripts don't end up in queues, DLQs, or their logs.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class WorkerMessage(BaseModel):
    """Base class for every message. Subclasses narrow ``type`` and ``version`` to literals."""

    # frozen: a handler shouldn't be able to mutate the message it was given.
    model_config = ConfigDict(frozen=True)

    type: str
    version: int
    idempotency_key: str = Field(min_length=1, max_length=200)


class PingMessage(WorkerMessage):
    """A no-op message that proves the pipeline end to end (queue -> registry -> DB)."""

    type: Literal["ping"] = "ping"
    version: Literal[1] = 1
