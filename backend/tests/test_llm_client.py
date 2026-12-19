"""The LLM wrapper, with the Anthropic SDK client mocked. No network, no AWS credentials."""

import logging
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock

import anthropic
import httpx2
import pytest
from anthropic import AsyncAnthropicBedrockMantle
from anthropic.types import Message, MessageParam

from app.ai.client import (
    BedrockLLM,
    LLMRefusalError,
    LLMRequestError,
    LLMStopReasonError,
    LLMTruncatedError,
    LLMUnavailableError,
    LLMUsage,
    build_llm_client,
)
from app.ai.fake import FakeLLM
from app.ai.tasks import DEFAULT_MODEL, TASK_CONFIGS, LLMTask, config_for
from tests.conftest import make_settings

SECRET = "I told nobody about the diagnosis"
ANSWER = "You sounded worried about the diagnosis"
MESSAGES: list[MessageParam] = [{"role": "user", "content": SECRET}]


def make_message(
    stop_reason: str = "end_turn", text: str = ANSWER, category: str | None = None
) -> Message:
    return Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": DEFAULT_MODEL,
            "content": [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "text", "text": text},
            ],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "stop_details": (
                {"type": "refusal", "category": category, "explanation": SECRET}
                if stop_reason == "refusal"
                else None
            ),
            "usage": {
                "input_tokens": 120,
                "output_tokens": 45,
                "cache_read_input_tokens": 100,
                "cache_creation_input_tokens": None,
            },
        }
    )


def make_llm(
    response: Message | Exception, model_override: str | None = None
) -> tuple[BedrockLLM, AsyncMock]:
    create = AsyncMock(side_effect=[response])
    sdk = MagicMock()
    sdk.messages.create = create
    return BedrockLLM(cast(AsyncAnthropicBedrockMantle, sdk), model_override=model_override), create


async def test_complete_returns_text_and_usage_with_task_config() -> None:
    llm, create = make_llm(make_message())

    result = await llm.complete(LLMTask.RECAP, system="Be kind.", messages=MESSAGES)

    assert result.text == ANSWER  # thinking blocks are skipped
    assert result.usage == LLMUsage(input_tokens=120, output_tokens=45, cache_read_input_tokens=100)
    config = TASK_CONFIGS[LLMTask.RECAP]
    create.assert_awaited_once_with(
        model=config.model,
        max_tokens=config.max_tokens,
        system="Be kind.",
        messages=MESSAGES,
        output_config={"effort": config.effort},
    )


async def test_model_override_applies_to_every_task() -> None:
    llm, create = make_llm(make_message(), model_override="anthropic.claude-haiku-5-5")

    await llm.complete(LLMTask.ASK, system="", messages=MESSAGES)

    assert create.await_args is not None
    assert create.await_args.kwargs["model"] == "anthropic.claude-haiku-5-5"
    assert create.await_args.kwargs["output_config"] == {"effort": "medium"}


def test_every_task_has_a_bedrock_config() -> None:
    assert set(TASK_CONFIGS) == set(LLMTask)
    for config in TASK_CONFIGS.values():
        assert config.model.startswith("anthropic.")
        assert config.max_tokens > 0
    assert config_for(LLMTask.PROMPTS).effort == "low"
    assert config_for(LLMTask.PROMPTS, "anthropic.x").model == "anthropic.x"


async def test_refusal_raises_with_category() -> None:
    llm, _ = make_llm(make_message("refusal", category="bio"))

    with pytest.raises(LLMRefusalError) as excinfo:
        await llm.complete(LLMTask.ENTRY_ANALYSIS, system="", messages=MESSAGES)

    assert excinfo.value.category == "bio"
    assert excinfo.value.code == "llm_refusal"


@pytest.mark.parametrize(
    ("stop_reason", "error"),
    [
        ("max_tokens", LLMTruncatedError),
        ("pause_turn", LLMStopReasonError),
        ("tool_use", LLMStopReasonError),
        ("model_context_window_exceeded", LLMStopReasonError),
    ],
)
async def test_non_success_stop_reasons_raise(stop_reason: str, error: type[Exception]) -> None:
    llm, _ = make_llm(make_message(stop_reason))

    with pytest.raises(error):
        await llm.complete(LLMTask.ENTRY_ANALYSIS, system="", messages=MESSAGES)


def _status_error(cls: type[anthropic.APIStatusError], status: int) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://bedrock-mantle.us-east-1.api.aws/anthropic")
    response = httpx2.Response(status, request=request, json={"error": SECRET})
    return cls(SECRET, response=response, body={"error": SECRET})


@pytest.mark.parametrize(
    ("exc", "error"),
    [
        (_status_error(anthropic.RateLimitError, 429), LLMUnavailableError),
        (_status_error(anthropic.InternalServerError, 500), LLMUnavailableError),
        (_status_error(anthropic.PermissionDeniedError, 403), LLMRequestError),
        (_status_error(anthropic.BadRequestError, 400), LLMRequestError),
    ],
)
async def test_api_errors_map_to_llm_errors(
    exc: Exception, error: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    llm, _ = make_llm(exc)

    with caplog.at_level(logging.DEBUG), pytest.raises(error) as excinfo:
        await llm.complete(LLMTask.ASK, system="", messages=MESSAGES)

    # The provider's error body never reaches logs or the traceback chain.
    assert excinfo.value.__cause__ is None
    assert SECRET not in caplog.text


async def test_logs_usage_but_never_content(caplog: pytest.LogCaptureFixture) -> None:
    llm, _ = make_llm(make_message())

    with caplog.at_level(logging.DEBUG):
        await llm.complete(LLMTask.RECAP, system=SECRET, messages=MESSAGES)

    assert "task=recap" in caplog.text
    assert "input_tokens=120" in caplog.text
    assert "output_tokens=45" in caplog.text
    assert "cache_read_tokens=100" in caplog.text
    assert "stop_reason=end_turn" in caplog.text
    assert SECRET not in caplog.text
    assert ANSWER not in caplog.text


async def test_refusal_is_logged_without_explanation(caplog: pytest.LogCaptureFixture) -> None:
    llm, _ = make_llm(make_message("refusal", category="cyber"))

    with caplog.at_level(logging.DEBUG), pytest.raises(LLMRefusalError):
        await llm.complete(LLMTask.ASK, system="", messages=MESSAGES)

    assert "stop_reason=refusal" in caplog.text
    assert SECRET not in caplog.text  # stop_details.explanation is free text


async def test_build_llm_client_needs_no_credentials_or_network() -> None:
    llm = build_llm_client(make_settings(bedrock_region="us-west-2"))
    sdk = cast(Any, llm)._client
    assert "bedrock-mantle.us-west-2" in str(sdk.base_url)
    await llm.aclose()


# ---------------------------------------------------------------- FakeLLM


async def test_fake_returns_queued_responses_in_order_and_records_calls() -> None:
    fake = FakeLLM()
    fake.queue_text("first")
    fake.queue_text("second", usage=LLMUsage(input_tokens=1, output_tokens=2))

    one = await fake.complete(LLMTask.PROMPTS, system="sys", messages=MESSAGES)
    two = await fake.complete(LLMTask.RECAP, system="sys2", messages=MESSAGES)

    assert (one.text, two.text) == ("first", "second")
    assert two.usage.output_tokens == 2
    assert one.model == config_for(LLMTask.PROMPTS).model
    assert [c.task for c in fake.calls] == [LLMTask.PROMPTS, LLMTask.RECAP]
    assert fake.calls[1].system == "sys2"
    assert fake.calls[0].messages == MESSAGES


async def test_fake_simulates_refusal_truncation_and_outage() -> None:
    fake = FakeLLM()
    fake.queue_stop("refusal", category="bio")
    fake.queue_stop("max_tokens", text="half an ans")
    fake.queue_error(LLMUnavailableError())

    with pytest.raises(LLMRefusalError) as refusal:
        await fake.complete(LLMTask.ASK, system="", messages=MESSAGES)
    assert refusal.value.category == "bio"
    with pytest.raises(LLMTruncatedError):
        await fake.complete(LLMTask.ASK, system="", messages=MESSAGES)
    with pytest.raises(LLMUnavailableError):
        await fake.complete(LLMTask.ASK, system="", messages=MESSAGES)
    assert len(fake.calls) == 3


async def test_fake_fails_loudly_when_nothing_is_queued() -> None:
    with pytest.raises(AssertionError, match="unexpected"):
        await FakeLLM().complete(LLMTask.ASK, system="", messages=MESSAGES)
