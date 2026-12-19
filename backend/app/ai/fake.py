"""A scripted stand-in for Claude, for tests (and offline local runs).

Queue what the "model" should answer, run the code under test, then inspect ``calls``:

    llm = FakeLLM()
    llm.queue_text('{"mood": 4}')
    llm.queue_stop("refusal", category="bio")
    ...
    assert llm.calls[0].task is LLMTask.ENTRY_ANALYSIS

It applies the same stop-reason rules as the real client, so a queued refusal raises
LLMRefusalError exactly as Bedrock's would.
"""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

from anthropic.types import MessageParam

from app.ai.client import LLMError, LLMResult, LLMUsage, raise_for_stop_reason
from app.ai.tasks import LLMTask, config_for


@dataclass(frozen=True)
class LLMCall:
    task: LLMTask
    system: str
    messages: list[MessageParam]


class FakeLLM:
    def __init__(self) -> None:
        self._queue: deque[LLMResult | LLMError] = deque()
        self.calls: list[LLMCall] = []

    def queue_text(self, text: str, *, usage: LLMUsage | None = None) -> None:
        self._queue.append(self._result(text, "end_turn", usage=usage))

    def queue_stop(self, stop_reason: str, *, text: str = "", category: str | None = None) -> None:
        """Simulate a non-success ending, e.g. "refusal" or "max_tokens"."""
        self._queue.append(self._result(text, stop_reason, category=category))

    def queue_error(self, error: LLMError) -> None:
        """Simulate a failed call, e.g. LLMUnavailableError() for a Bedrock outage."""
        self._queue.append(error)

    async def complete(
        self, task: LLMTask, *, system: str, messages: Sequence[MessageParam]
    ) -> LLMResult:
        self.calls.append(LLMCall(task, system, list(messages)))
        if not self._queue:
            # Fail loudly: a test that didn't script an answer shouldn't get a made-up one.
            raise AssertionError(f"FakeLLM got an unexpected {task} call; queue a response")
        item = self._queue.popleft()
        if isinstance(item, LLMError):
            raise item
        result = LLMResult(
            text=item.text,
            model=config_for(task).model,
            stop_reason=item.stop_reason,
            usage=item.usage,
            refusal_category=item.refusal_category,
        )
        raise_for_stop_reason(result)
        return result

    @staticmethod
    def _result(
        text: str,
        stop_reason: str,
        *,
        usage: LLMUsage | None = None,
        category: str | None = None,
    ) -> LLMResult:
        return LLMResult(
            text=text,
            model="",  # filled in per call, from the task's config
            stop_reason=stop_reason,
            usage=usage or LLMUsage(input_tokens=10, output_tokens=5),
            refusal_category=category,
        )
