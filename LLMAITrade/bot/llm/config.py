"""LLM configuration.

Defaults target the Google AI Studio FREE tier. Note (verified June 2026, but
Google changes these often - confirm in your console):

    gemini-2.5-flash-lite : ~15 RPM, ~1000 RPD   <- fits a 5-min loop (288/day)
    gemini-2.5-flash      : ~10 RPM, ~250 RPD     <- a 5-min loop would NOT fit
    gemini-2.5-pro        : ~5 RPM,  ~25-100 RPD

So the default model is flash-lite and rpd_limit is set conservatively. The bot
counts its own requests and stops calling (-> HOLD) before exceeding the quota,
rather than getting surprised by 429s.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LlmConfig:
    model: str = "gemini-2.5-flash-lite"
    rpm_limit: int = 12          # below the ~15 nominal cap, leaves headroom
    rpd_limit: int = 900         # below the ~1000 nominal cap, leaves headroom
    temperature: str = "0"       # determinism-leaning; stored as str (Decimal-safe)
    timeout_s: int = 25
    max_output_tokens: int = 512
    # Persona/style only - NOT risk rules. Risk lives in the Risk Manager.
    persona: str = "disciplined mean-reversion trader who fades extremes back toward the mean"
