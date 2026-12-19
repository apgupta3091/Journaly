"""Which model, effort and output budget each kind of LLM call uses.

Keeping this in one table means a cost or quality change is a one-line, reviewable diff,
instead of a model string hunted down across services.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType
from typing import Literal

# Bedrock model IDs are the first-party IDs with an "anthropic." prefix.
DEFAULT_MODEL = "anthropic.claude-opus-5-5"

# `effort` trades thoroughness for tokens (cost and latency) within one model. On Claude Opus
# 5.5 thinking is always on, and effort is the knob that controls how much it thinks.
Effort = Literal["low", "medium", "high", "xhigh", "max"]


class LLMTask(StrEnum):
    ENTRY_ANALYSIS = "entry_analysis"  # insights from one transcript
    PROMPTS = "prompts"  # short journaling prompts
    RECAP = "recap"  # weekly/monthly/yearly "Wrapped" narrative
    ASK = "ask"  # answer a question about your own journal


@dataclass(frozen=True)
class TaskConfig:
    model: str
    effort: Effort
    # Hard cap on output tokens, thinking included. Hitting it truncates the answer, which
    # the client reports as an error, so these are generous rather than tight.
    max_tokens: int


TASK_CONFIGS = MappingProxyType(
    {
        LLMTask.ENTRY_ANALYSIS: TaskConfig(DEFAULT_MODEL, "medium", 16_000),
        # Simple and high-volume: low effort is cheaper and faster with little quality loss.
        LLMTask.PROMPTS: TaskConfig(DEFAULT_MODEL, "low", 8_000),
        # The showcase feature, run once per period: worth more thought.
        LLMTask.RECAP: TaskConfig(DEFAULT_MODEL, "high", 16_000),
        LLMTask.ASK: TaskConfig(DEFAULT_MODEL, "medium", 16_000),
    }
)


def config_for(task: LLMTask, model_override: str | None = None) -> TaskConfig:
    config = TASK_CONFIGS[task]
    return replace(config, model=model_override) if model_override else config
