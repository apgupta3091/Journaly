"""Worker framework: message parsing, dispatch, idempotency, and partial batch failures."""

import json
from collections.abc import AsyncIterator, Iterator
from typing import Literal

import pytest
from moto import mock_aws
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import ProcessedMessage
from app.workers.handlers import registry as app_registry
from app.workers.lambda_handler import handle_sqs_event
from app.workers.local import run_once
from app.workers.messages import PingMessage, WorkerMessage
from app.workers.processing import QueueRecord, process_batch
from app.workers.registry import HandlerRegistry, InvalidMessageError
from app.workers.sqs import SqsQueue, build_sqs_client


class FailMessage(WorkerMessage):
    type: Literal["fail"] = "fail"
    version: Literal[1] = 1


class RecordingRegistry(HandlerRegistry):
    """A registry whose ping handler records the keys it saw, and whose fail handler raises."""

    def __init__(self) -> None:
        super().__init__()
        self.handled: list[str] = []

        @self.register(PingMessage)
        async def ping(message: PingMessage, session: AsyncSession) -> None:
            self.handled.append(message.idempotency_key)

        @self.register(FailMessage)
        async def fail(message: FailMessage, session: AsyncSession) -> None:
            raise RuntimeError("boom")


@pytest.fixture
def registry() -> RecordingRegistry:
    return RecordingRegistry()


@pytest.fixture
async def sessionmaker(db_engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Like the worker's sessionmaker, but every session joins one transaction that is rolled
    back after the test (each session.begin() becomes a SAVEPOINT inside it)."""
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        yield async_sessionmaker(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        await transaction.rollback()


async def processed_keys(sessionmaker: async_sessionmaker[AsyncSession]) -> list[str]:
    async with sessionmaker() as session:
        rows = await session.scalars(select(ProcessedMessage.idempotency_key))
        return sorted(rows)


def ping_body(key: str) -> str:
    return PingMessage(idempotency_key=key).model_dump_json()


# ---------------------------------------------------------------- parsing and dispatch


def test_parse_returns_typed_message(registry: RecordingRegistry) -> None:
    message = registry.parse('{"type": "ping", "version": 1, "idempotency_key": "k1"}')

    assert message == PingMessage(idempotency_key="k1")


def test_parse_ignores_unknown_fields(registry: RecordingRegistry) -> None:
    # Producers may add optional fields before every worker is upgraded.
    body = '{"type": "ping", "version": 1, "idempotency_key": "k1", "added_later": true}'

    assert registry.parse(body) == PingMessage(idempotency_key="k1")


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("not json", "malformed_message"),
        ('{"version": 1}', "malformed_message"),
        ('{"type": "nope", "version": 1, "idempotency_key": "k"}', "unknown_message_type"),
        ('{"type": "ping", "version": 2, "idempotency_key": "k"}', "invalid_message"),
        ('{"type": "ping", "version": 1}', "invalid_message"),
        ('{"type": "ping", "version": 1, "idempotency_key": ""}', "invalid_message"),
    ],
)
def test_parse_rejects_bad_messages(registry: RecordingRegistry, body: str, code: str) -> None:
    with pytest.raises(InvalidMessageError) as exc_info:
        registry.parse(body)

    assert exc_info.value.code == code
    # No ValidationError (whose text echoes the input) is chained into the traceback.
    error = exc_info.value
    assert error.__cause__ is None
    assert error.__context__ is None or error.__suppress_context__


def test_registering_a_type_twice_fails(registry: RecordingRegistry) -> None:
    with pytest.raises(ValueError, match="already registered"):

        @registry.register(PingMessage)
        async def again(message: PingMessage, session: AsyncSession) -> None: ...


def test_app_registry_handles_ping() -> None:
    assert "ping" in app_registry.message_types


async def test_app_ping_handler_runs(sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    failed = await process_batch([QueueRecord("m1", ping_body("k1"))], sessionmaker, app_registry)

    assert failed == []
    assert await processed_keys(sessionmaker) == ["k1"]


# ---------------------------------------------------------------- idempotency and failures


async def test_duplicate_delivery_is_processed_once(
    sessionmaker: async_sessionmaker[AsyncSession], registry: RecordingRegistry
) -> None:
    # Two SQS messages (different message IDs) carrying the same piece of work.
    records = [QueueRecord("m1", ping_body("k1")), QueueRecord("m2", ping_body("k1"))]

    failed = await process_batch(records, sessionmaker, registry)
    failed += await process_batch(records[:1], sessionmaker, registry)  # a later redelivery

    assert failed == []
    assert registry.handled == ["k1"]
    assert await processed_keys(sessionmaker) == ["k1"]


async def test_failures_are_reported_per_message(
    sessionmaker: async_sessionmaker[AsyncSession], registry: RecordingRegistry
) -> None:
    records = [
        QueueRecord("ok-1", ping_body("k1")),
        QueueRecord("handler-error", FailMessage(idempotency_key="k2").model_dump_json()),
        QueueRecord("poison", "not json"),
        QueueRecord("ok-2", ping_body("k3")),
    ]

    failed = await process_batch(records, sessionmaker, registry)

    assert failed == ["handler-error", "poison"]
    assert registry.handled == ["k1", "k3"]
    # The failed handler's claim was rolled back with its transaction, so a retry can run.
    assert await processed_keys(sessionmaker) == ["k1", "k3"]


async def test_failures_do_not_log_message_bodies(
    sessionmaker: async_sessionmaker[AsyncSession],
    registry: RecordingRegistry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "today I felt very anxious"
    body = json.dumps({"type": "ping", "version": 9, "idempotency_key": secret})

    await process_batch([QueueRecord("m1", body)], sessionmaker, registry)

    assert "invalid_message" in caplog.text
    assert secret not in caplog.text


# ---------------------------------------------------------------- Lambda entrypoint


async def test_lambda_reports_only_failed_items(
    sessionmaker: async_sessionmaker[AsyncSession], registry: RecordingRegistry
) -> None:
    event = {
        "Records": [
            {"messageId": "good", "body": ping_body("k1"), "eventSource": "aws:sqs"},
            {"messageId": "bad", "body": "{}", "eventSource": "aws:sqs"},
        ]
    }

    response = await handle_sqs_event(event, sessionmaker, registry)

    assert response == {"batchItemFailures": [{"itemIdentifier": "bad"}]}


# ---------------------------------------------------------------- local runner (moto SQS)


@pytest.fixture
def queue(settings: Settings, aws_credentials: None) -> Iterator[SqsQueue]:
    with mock_aws():
        client = build_sqs_client(settings)
        queue_url = client.create_queue(QueueName="journaly-worker-test")["QueueUrl"]
        yield SqsQueue(client, queue_url)


def queue_depth(queue: SqsQueue) -> tuple[int, int]:
    """(visible, in flight) message counts."""
    attributes = queue._client.get_queue_attributes(
        QueueUrl=queue._queue_url,
        AttributeNames=["ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"],
    )["Attributes"]
    return (
        int(attributes["ApproximateNumberOfMessages"]),
        int(attributes["ApproximateNumberOfMessagesNotVisible"]),
    )


async def test_local_runner_deletes_successes_and_leaves_failures(
    queue: SqsQueue,
    sessionmaker: async_sessionmaker[AsyncSession],
    registry: RecordingRegistry,
) -> None:
    await queue.send(PingMessage(idempotency_key="k1"))
    await queue.send(FailMessage(idempotency_key="k2"))

    received = await run_once(queue, sessionmaker, registry, wait_seconds=0)

    assert received == 2
    assert registry.handled == ["k1"]
    # The failed message wasn't deleted: it's in flight and will reappear for a retry.
    assert queue_depth(queue) == (0, 1)


async def test_local_runner_with_empty_queue(
    queue: SqsQueue,
    sessionmaker: async_sessionmaker[AsyncSession],
    registry: RecordingRegistry,
) -> None:
    assert await run_once(queue, sessionmaker, registry, wait_seconds=0) == 0
