"""Quick connectivity check for the Gemini provider.

Reads GEMINI_API_KEY from the environment, makes one tiny request, and prints
the result. Does NOT print your key. Run:

    python scripts/check_gemini.py
"""

from __future__ import annotations

import os

from bot.llm.config import LlmConfig
from bot.llm.provider.gemini import GeminiProvider


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        print("GEMINI_API_KEY is not set in this shell.")
        print('Set it first:  $env:GEMINI_API_KEY = "your-key"')
        return

    cfg = LlmConfig()
    print(f"model: {cfg.model}")
    provider = GeminiProvider(cfg)
    resp = provider.generate(
        "You return only JSON.",
        'Reply with exactly: {"ok": true}',
    )
    print("error        :", resp.error)
    print("text         :", resp.raw_text)
    print("latency_ms   :", resp.latency_ms)
    print("total_tokens :", resp.total_tokens)
    print("finish_reason:", resp.finish_reason)


if __name__ == "__main__":
    main()
