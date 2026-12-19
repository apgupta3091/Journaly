"""The one place the app talks to Claude.

Services depend on the small ``LLMClient`` protocol, not on the Anthropic SDK. In production
that is ``BedrockLLM`` (Claude on Amazon Bedrock); in tests it is ``FakeLLM``
(app/ai/fake.py). Swapping them needs no change in the calling code, and no test ever calls
a real model.

Privacy rule: prompts and completions are journal content, i.e. personal data. This module
logs only metadata (task, model, stop reason, token counts, latency), never text, and never
the provider's raw responses or error bodies.
"""

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import anthropic
from anthropic import AsyncAnthropicBedrockMantle
from anthropic.types import Message, MessageParam
from fastapi import Request

from app.ai.tasks import LLMTask, config_for
from app.core.config import Settings

logger = logging.getLogger(__name__)

# Stop reasons that mean "the model finished its answer". Everything else is an error here.
# (Later PRs that add tool use will also accept "tool_use".)
SUCCESS_STOP_REASONS = frozenset({"end_turn", "stop_sequence"})


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    # Prompt caching: reads are billed at ~0.1x input, writes at ~1.25x.
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    stop_reason: str | None
    usage: LLMUsage
    latency_ms: float = 0.0
    # Only set when stop_reason is "refusal", e.g. "bio" or "cyber". May be None even then.
    refusal_category: str | None = None


# ---------------------------------------------------------------- errors
# Each error has a short ``code``, safe to log and to store in entries.error_message.


class LLMError(Exception):
    code = "llm_error"

    def __init__(self, detail: str | None = None) -> None:
        super().__init__(detail or self.code)


class LLMRefusalError(LLMError):
    """Claude declined (HTTP 200, stop_reason "refusal"). Retrying the same input won't help."""

    code = "llm_refusal"

    def __init__(self, category: str | None) -> None:
        super().__init__(f"{self.code}:{category or 'unspecified'}")
        self.category = category


class LLMTruncatedError(LLMError):
    """Hit max_tokens, so the answer is cut off. Using half an answer would be a silent bug."""

    code = "llm_max_tokens"


class LLMStopReasonError(LLMError):
    """Any other stop reason we don't handle yet (pause_turn, tool_use, context overflow)."""

    code = "llm_unexpected_stop"

    def __init__(self, stop_reason: str | None) -> None:
        super().__init__(f"{self.code}:{stop_reason}")
        self.stop_reason = stop_reason


class LLMUnavailableError(LLMError):
    """Bedrock is unreachable, throttling or failing (after the SDK's own retries).
    Temporary: a worker should let the message be retried."""

    code = "llm_unavailable"


class LLMRequestError(LLMError):
    """Bedrock rejected the request (4xx other than 429): a bug or IAM/model-access problem
    on our side, so retrying won't help."""

    code = "llm_bad_request"


def raise_for_stop_reason(result: LLMResult) -> None:
    """Shared by the real and fake clients, so tests exercise the same rules."""
    if result.stop_reason in SUCCESS_STOP_REASONS:
        return
    if result.stop_reason == "refusal":
        raise LLMRefusalError(result.refusal_category)
    if result.stop_reason == "max_tokens":
        raise LLMTruncatedError()
    raise LLMStopReasonError(result.stop_reason)


# ---------------------------------------------------------------- interface


class LLMClient(Protocol):
    async def complete(
        self, task: LLMTask, *, system: str, messages: Sequence[MessageParam]
    ) -> LLMResult:
        """Run one request. Returns only complete answers; raises an ``LLMError`` otherwise."""
        ...


# ---------------------------------------------------------------- Bedrock implementation


class BedrockLLM:
    def __init__(
        self, client: AsyncAnthropicBedrockMantle, *, model_override: str | None = None
    ) -> None:
        self._client = client
        self._model_override = model_override

    async def complete(
        self, task: LLMTask, *, system: str, messages: Sequence[MessageParam]
    ) -> LLMResult:
        config = config_for(task, self._model_override)
        started = time.perf_counter()
        try:
            # Non-streaming is fine up to ~16k max_tokens; beyond that the SDK requires
            # streaming to avoid HTTP timeouts. No `thinking` param: Opus 5.5 always thinks
            # adaptively, and effort controls how much.
            response = await self._client.messages.create(
                model=config.model,
                max_tokens=config.max_tokens,
                system=system,
                messages=list(messages),
                output_config={"effort": config.effort},
            )
        # Most specific first. `from None` keeps the provider's error body (which we never
        # log) out of the traceback. Status code and request ID are enough to debug with.
        except (anthropic.APIConnectionError, anthropic.RateLimitError) as exc:
            logger.warning("LLM call task=%s failed: %s", task, type(exc).__name__)
            raise LLMUnavailableError() from None
        except anthropic.APIStatusError as exc:
            logger.error(
                "LLM call task=%s failed: %s status=%d request_id=%s",
                task,
                type(exc).__name__,
                exc.status_code,
                exc.request_id,
            )
            error = LLMUnavailableError() if exc.status_code >= 500 else LLMRequestError()
            raise error from None
        latency_ms = (time.perf_counter() - started) * 1000

        result = _to_result(response, latency_ms)
        # Log before checking the stop reason: a refused or truncated call is still billed.
        log_usage(task, result)
        raise_for_stop_reason(result)
        return result

    async def aclose(self) -> None:
        await self._client.close()


def _to_result(response: Message, latency_ms: float) -> LLMResult:
    usage = response.usage
    return LLMResult(
        # Skip thinking blocks: only the text blocks are the answer.
        text="".join(block.text for block in response.content if block.type == "text"),
        model=response.model,
        stop_reason=response.stop_reason,
        usage=LLMUsage(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_input_tokens=usage.cache_read_input_tokens or 0,
            cache_creation_input_tokens=usage.cache_creation_input_tokens or 0,
        ),
        latency_ms=latency_ms,
        # stop_details is only populated on refusals. Its `explanation` is free text, so we
        # keep just the category.
        refusal_category=response.stop_details.category if response.stop_details else None,
    )


def log_usage(task: LLMTask, result: LLMResult) -> None:
    """Metadata only: enough to track cost and latency per task, nothing a user wrote."""
    level = logging.INFO if result.stop_reason in SUCCESS_STOP_REASONS else logging.WARNING
    usage = result.usage
    logger.log(
        level,
        "LLM call task=%s model=%s stop_reason=%s latency_ms=%.0f input_tokens=%d"
        " output_tokens=%d cache_read_tokens=%d cache_write_tokens=%d",
        task,
        result.model,
        result.stop_reason,
        result.latency_ms,
        usage.input_tokens,
        usage.output_tokens,
        usage.cache_read_input_tokens,
        usage.cache_creation_input_tokens,
    )


# ---------------------------------------------------------------- wiring


def build_llm_client(settings: Settings) -> BedrockLLM:
    """One client per process (it pools HTTPS connections). Creating it makes no network
    call; credentials are looked up on the first request, from the ECS task role on AWS or
    your ~/.aws profile locally, and requests are SigV4-signed with them."""
    client = AsyncAnthropicBedrockMantle(
        aws_region=settings.bedrock_region or settings.aws_region,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )
    return BedrockLLM(client, model_override=settings.llm_model_override)


def get_llm_client(request: Request) -> LLMClient:
    """FastAPI dependency. Tests override it with a FakeLLM."""
    client: LLMClient = request.app.state.llm_client
    return client
