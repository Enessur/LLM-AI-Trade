"""Provider-agnostic LLM interface.

The whole system talks ONLY to this interface. Gemini, OpenAI, Anthropic,
OpenRouter, or a local model are each just an adapter. The decision layer must
not know or care which provider is behind it.

A provider NEVER raises for an API/network problem - it returns a
ProviderResponse with `error` set. The caller turns any error into a HOLD.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderResponse:
    raw_text: str | None          # the model's text output (expected: JSON)
    model: str
    latency_ms: int = 0
    total_tokens: int | None = None
    finish_reason: str | None = None
    error: str | None = None      # set on any failure; raw_text is then None

    @property
    def ok(self) -> bool:
        return self.error is None and bool(self.raw_text)


class LLMProvider(ABC):
    @abstractmethod
    def generate(self, system_prompt: str, user_prompt: str) -> ProviderResponse:
        """Return the model's response. Must not raise on API/network errors."""
