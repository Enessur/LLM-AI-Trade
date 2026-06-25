"""Mock provider for tests and offline demos. No network, fully deterministic.

Can be configured to return a fixed payload, simulate an error, or cycle through
a list of responses - so we can test the success path AND every failure path
(error -> HOLD, malformed JSON -> HOLD) without a real key.
"""

from __future__ import annotations

from bot.llm.provider.base import LLMProvider, ProviderResponse


class MockProvider(LLMProvider):
    def __init__(
        self,
        responses: list[str] | None = None,
        fixed: str | None = None,
        error: str | None = None,
        model: str = "mock",
    ) -> None:
        self._responses = responses
        self._fixed = fixed
        self._error = error
        self._model = model
        self._i = 0
        self.calls = 0

    def generate(self, system_prompt: str, user_prompt: str) -> ProviderResponse:
        self.calls += 1
        if self._error is not None:
            return ProviderResponse(raw_text=None, model=self._model, error=self._error)
        if self._responses is not None:
            text = self._responses[min(self._i, len(self._responses) - 1)]
            self._i += 1
        else:
            text = self._fixed or "{}"
        return ProviderResponse(raw_text=text, model=self._model, total_tokens=42)
