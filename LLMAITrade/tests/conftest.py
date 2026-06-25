"""Shared fixtures and builders for the safety-core tests.

Builders take keyword overrides so each test changes exactly one variable —
this keeps the negative tests honest (only the thing under test differs).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from bot.common.types import Action, PositionIntent, Side, TimeInForce
from bot.config.risk_config import RiskConfig
from bot.contracts.decision import Decision
from bot.contracts.market import AccountState, MarketContext, Position
from bot.risk.manager import RiskManager

NOW = datetime(2026, 6, 20, 12, 0, 0)
ENTRY = Decimal("100000")  # BTC mid price reference


def D(v: str | int) -> Decimal:
    return Decimal(str(v))


@pytest.fixture
def config() -> RiskConfig:
    return RiskConfig(
        version="test-v1",
        max_leverage=3,
        max_notional_usdc=D("200"),
        max_position_size=D("0.05"),
        max_open_positions=1,
        max_risk_per_trade_pct=D("0.01"),
        max_risk_per_trade_usdc=D("10"),
        max_daily_loss_usdc=D("30"),
        max_daily_loss_pct=D("0.05"),
        max_total_drawdown_pct=D("0.20"),
        daily_risk_budget_usdc=D("30"),
        max_trades_per_day=10,
        cooldown_seconds=300,
        post_loss_cooldown_seconds=900,
        min_confidence=D("0.6"),
        max_atr_pct=D("0.03"),
        max_spread_bps=D("5"),
        max_abs_funding_rate=D("0.001"),
        require_stop_loss=True,
        require_take_profit=False,
        min_stop_distance_pct=D("0.003"),
        max_stop_distance_pct=D("0.05"),
        clamp_instead_of_reject=True,
        min_order_notional_usdc=D("10"),
    )


@pytest.fixture
def rm(config: RiskConfig) -> RiskManager:
    return RiskManager(config)


def make_decision(**overrides) -> Decision:
    base = dict(
        schema_version="1.0",
        action=Action.BUY,
        symbol="BTC",
        confidence=D("0.8"),
        position_intent=PositionIntent.OPEN_LONG,
        notional_usdc=D("0"),
        risk_usdc=D("0"),
        leverage=2,
        stop_loss=D("99000"),   # 1% below entry -> valid long stop
        take_profit=D("102000"),
        time_in_force=TimeInForce.GTC,
        reasoning_summary="test",
    )
    base.update(overrides)
    return Decision(**base)


def make_account(**overrides) -> AccountState:
    base = dict(
        equity_usdc=D("1000"),
        balance_usdc=D("1000"),
        available_margin_usdc=D("1000"),
        day_start_equity_usdc=D("1000"),
        high_water_mark_usdc=D("1000"),
        realized_pnl_today_usdc=D("0"),
        risk_deployed_today_usdc=D("0"),
        open_positions=(),
        trades_today=0,
        last_trade_at=None,
        last_closed_trade_at=None,
        last_closed_trade_was_loss=False,
    )
    base.update(overrides)
    return AccountState(**base)


def make_market(**overrides) -> MarketContext:
    base = dict(
        symbol="BTC",
        timestamp=NOW,
        mid_price=ENTRY,
        atr=D("1000"),       # atr_pct = 0.01
        spread_bps=D("1"),
        funding_rate=D("0"),
    )
    base.update(overrides)
    return MarketContext(**base)


def make_position(**overrides) -> Position:
    base = dict(
        symbol="BTC",
        side=Side.LONG,
        size=D("0.01"),
        entry_price=ENTRY,
        unrealized_pnl_usdc=D("0"),
        leverage=2,
        stop_loss=D("99000"),
        take_profit=D("102000"),
        opened_at=NOW,
    )
    base.update(overrides)
    return Position(**base)
