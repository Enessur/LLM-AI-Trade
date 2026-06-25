from __future__ import annotations

from decimal import Decimal

from bot.common.types import Action, PositionIntent
from bot.config.risk_config import RiskConfig
from bot.features.engine import FeatureSet
from bot.llm.config import LlmConfig
from bot.llm.provider.mock import MockProvider
from bot.llm.ratelimit import RateLimiter
from bot.llm.strategy import LlmStrategy

from .conftest import NOW, make_account, make_market

VALID = (
    '{"schema_version":"1.0","action":"BUY","symbol":"BTC","confidence":0.72,'
    '"position_intent":"OPEN_LONG","notional_usdc":100,"risk_usdc":5,"leverage":2,'
    '"stop_loss":99000,"take_profit":102000,"time_in_force":"GTC",'
    '"reasoning_summary":"uptrend"}'
)


def _features() -> FeatureSet:
    return FeatureSet(
        price=Decimal("100000"), rsi=Decimal("55"),
        ema_fast=Decimal("100000"), ema_slow=Decimal("99000"), ema_long=Decimal("98000"),
        macd_line=Decimal("10"), macd_signal=Decimal("5"), macd_hist=Decimal("5"),
        atr=Decimal("800"), atr_pct=Decimal("0.008"), volume_ratio=Decimal("1.1"),
        volume_spike=False, trend="up", regime="trend", high_vol=False,
    )


def _strategy(provider, config: RiskConfig, rpm=100, rpd=100) -> LlmStrategy:
    return LlmStrategy(provider, LlmConfig(), config, RateLimiter(rpm, rpd))


def test_valid_response_returns_decision(config: RiskConfig):
    strat = _strategy(MockProvider(fixed=VALID), config)
    d = strat.propose(_features(), make_account(), make_market(), NOW)
    assert d.action == Action.BUY
    assert d.position_intent == PositionIntent.OPEN_LONG
    assert d.stop_loss == Decimal("99000")


def test_provider_error_is_hold(config: RiskConfig):
    strat = _strategy(MockProvider(error="http 429"), config)
    d = strat.propose(_features(), make_account(), make_market(), NOW)
    assert d.action == Action.HOLD


def test_malformed_json_is_hold(config: RiskConfig):
    strat = _strategy(MockProvider(fixed="not json at all"), config)
    d = strat.propose(_features(), make_account(), make_market(), NOW)
    assert d.action == Action.HOLD


def test_extra_field_is_hold(config: RiskConfig):
    bad = VALID[:-1] + ',"inject":"rm -rf"}'
    strat = _strategy(MockProvider(fixed=bad), config)
    d = strat.propose(_features(), make_account(), make_market(), NOW)
    assert d.action == Action.HOLD


def test_symbol_mismatch_is_hold(config: RiskConfig):
    eth = VALID.replace('"symbol":"BTC"', '"symbol":"ETH"')
    strat = _strategy(MockProvider(fixed=eth), config)
    d = strat.propose(_features(), make_account(), make_market(), NOW)
    assert d.action == Action.HOLD


def test_quota_exhausted_holds_without_calling_provider(config: RiskConfig):
    provider = MockProvider(fixed=VALID)
    strat = _strategy(provider, config, rpd=0)  # no daily budget at all
    d = strat.propose(_features(), make_account(), make_market(), NOW)
    assert d.action == Action.HOLD
    assert provider.calls == 0  # never spent a request


def test_raw_text_is_captured_for_audit(config: RiskConfig):
    strat = _strategy(MockProvider(fixed=VALID), config)
    strat.propose(_features(), make_account(), make_market(), NOW)
    assert strat.last_raw_text == VALID
