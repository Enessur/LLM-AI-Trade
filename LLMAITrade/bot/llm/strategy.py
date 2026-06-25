"""LlmStrategy - the LLM Decision Engine as a drop-in Strategy.

It implements the SAME interface as DummyStrategy, so the orchestrator, Risk
Manager, broker, and recorder are unchanged. Flow:

    rate-limit check -> build prompts -> provider.generate -> parse_decision

Every failure mode returns a fail-safe HOLD (never raises, never executes):
  * quota / rate limit reached     -> HOLD
  * provider error / network / 429 -> HOLD
  * empty or non-JSON output       -> HOLD
  * JSON fails schema validation   -> HOLD
  * symbol mismatch                -> HOLD

The raw model text is carried on the returned object for logging/audit.
"""

from __future__ import annotations

from datetime import datetime

from bot.config.risk_config import RiskConfig
from bot.contracts.decision import Decision, hold_decision, parse_decision
from bot.contracts.market import AccountState, MarketContext
from bot.features.engine import FeatureSet
from bot.llm.config import LlmConfig
from bot.llm.prompt import build_system, build_user
from bot.llm.provider.base import LLMProvider
from bot.llm.ratelimit import RateLimiter
from bot.strategy.base import Strategy


class LlmStrategy(Strategy):
    def __init__(
        self,
        provider: LLMProvider,
        cfg: LlmConfig,
        risk_config: RiskConfig,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self._provider = provider
        self._cfg = cfg
        self._risk = risk_config
        self._limiter = rate_limiter or RateLimiter(cfg.rpm_limit, cfg.rpd_limit)
        self.last_raw_text: str | None = None  # for logging/audit

    def propose(
        self,
        features: FeatureSet,
        account: AccountState,
        market: MarketContext,
        now: datetime,
    ) -> Decision:
        symbol = market.symbol
        self.last_raw_text = None

        allowed, reason = self._limiter.allow(now)
        if not allowed:
            return hold_decision(symbol, f"rate/quota: {reason}")

        system = build_system(self._cfg)
        user = build_user(features, account, market, self._risk)

        self._limiter.record(now)  # count the attempt against the quota
        resp = self._provider.generate(system, user)
        self.last_raw_text = resp.raw_text
        if not resp.ok:
            return hold_decision(symbol, f"provider: {resp.error}")

        parsed = parse_decision(resp.raw_text)
        if not parsed.ok or parsed.decision is None:
            return hold_decision(symbol, f"bad output: {'; '.join(parsed.errors)[:120]}")

        decision = parsed.decision
        if decision.symbol != symbol:
            return hold_decision(symbol, f"symbol mismatch: got {decision.symbol}")
        return decision
