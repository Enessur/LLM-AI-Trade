"""Google AI Studio (Gemini) provider. BYOK, stdlib only, never raises.

The API key is read from the environment (GEMINI_API_KEY) or passed in. It is
NEVER logged, never put in error messages, never stored. Uses JSON output mode
(responseMimeType=application/json) to make parsing reliable - but the caller
still validates with parse_decision; a provider can always misbehave.

This adapter is intentionally not unit-tested against the live API (that needs a
key and network). The MockProvider covers the logic; this is the real wire.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from bot.llm.config import LlmConfig
from bot.llm.provider.base import LLMProvider, ProviderResponse

_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiProvider(LLMProvider):
    def __init__(self, cfg: LlmConfig, api_key: str | None = None) -> None:
        self._cfg = cfg
        # BYOK: prefer explicit arg, else environment. Never hardcode.
        self._api_key = api_key or os.environ.get("GEMINI_API_KEY", "")

    def generate(self, system_prompt: str, user_prompt: str) -> ProviderResponse:
        if not self._api_key:
            return ProviderResponse(raw_text=None, model=self._cfg.model, error="missing GEMINI_API_KEY")

        url = _ENDPOINT.format(model=self._cfg.model) + f"?key={self._api_key}"
        body = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": float(self._cfg.temperature),
                "responseMimeType": "application/json",
                "maxOutputTokens": self._cfg.max_output_tokens,
            },
        }
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})

        start = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self._cfg.timeout_s) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            # Includes 429 (quota). Do NOT echo the URL (it carries the key).
            return ProviderResponse(raw_text=None, model=self._cfg.model,
                                    error=f"http {e.code}")
        except urllib.error.URLError as e:
            return ProviderResponse(raw_text=None, model=self._cfg.model,
                                    error=f"network: {e.reason}")
        except Exception as e:  # noqa: BLE001 - provider must never raise
            return ProviderResponse(raw_text=None, model=self._cfg.model,
                                    error=f"unexpected: {type(e).__name__}")

        latency_ms = int((time.monotonic() - start) * 1000)
        return self._parse(payload, latency_ms)

    def _parse(self, payload: dict, latency_ms: int) -> ProviderResponse:
        try:
            cand = payload["candidates"][0]
            text = cand["content"]["parts"][0]["text"]
            finish = cand.get("finishReason")
            tokens = payload.get("usageMetadata", {}).get("totalTokenCount")
        except (KeyError, IndexError, TypeError):
            return ProviderResponse(raw_text=None, model=self._cfg.model,
                                    error="malformed provider response")
        return ProviderResponse(
            raw_text=text, model=self._cfg.model, latency_ms=latency_ms,
            total_tokens=tokens, finish_reason=finish,
        )
