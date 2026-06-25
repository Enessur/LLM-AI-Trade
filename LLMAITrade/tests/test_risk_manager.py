"""Risk Manager tests — the critical safety module. Each rule gets a positive
and a negative case. Negative tests change exactly one variable from a known-good
baseline so the cause of rejection is unambiguous."""

from __future__ import annotations

from datetime import timedelta

from bot.common.types import Action, PositionIntent, RejectReason, Side
from bot.config.risk_config import RiskConfig
from bot.risk.manager import RiskManager

from .conftest import (
    ENTRY,
    NOW,
    D,
    make_account,
    make_decision,
    make_market,
    make_position,
)


# --------------------------------------------------------------- happy path
def test_valid_open_is_approved_and_sized(rm):
    v = rm.evaluate(make_decision(), make_account(), make_market(), NOW)
    assert v.approved
    assert v.reject_reason == RejectReason.NONE
    adj = v.adjusted_decision
    # risk-based notional (1000) is capped to max_notional_usdc (200).
    assert adj.notional_usdc == D("200")
    assert adj.leverage == 2
    # a notional cap should be recorded for auditability.
    assert any(c.field == "notional_usdc" for c in v.applied_caps)


def test_size_recomputed_from_risk_not_model(rm):
    # Model asks for tiny notional; risk manager honors it as an upper bound.
    v = rm.evaluate(make_decision(notional_usdc=D("50")), make_account(), make_market(), NOW)
    assert v.approved
    assert v.adjusted_decision.notional_usdc == D("50")


def test_leverage_is_clamped_and_recorded(rm):
    v = rm.evaluate(make_decision(leverage=10), make_account(), make_market(), NOW)
    assert v.approved
    assert v.adjusted_decision.leverage == 3
    assert any(c.field == "leverage" and c.capped_to == D("3") for c in v.applied_caps)


# --------------------------------------------------------------- HOLD / reduce
def test_hold_is_noop_approved(rm):
    d = make_decision(action=Action.HOLD, position_intent=PositionIntent.NONE,
                      stop_loss=None, take_profit=None)
    v = rm.evaluate(d, make_account(), make_market(), NOW)
    assert v.approved
    assert v.is_noop


def test_close_allowed_even_under_daily_loss_halt(rm):
    # Account is in a daily-loss halt, but closing must still be permitted.
    acct = make_account(equity_usdc=D("900"), open_positions=(make_position(),))
    d = make_decision(action=Action.SELL, position_intent=PositionIntent.CLOSE,
                      stop_loss=None, take_profit=None)
    v = rm.evaluate(d, acct, make_market(), NOW)
    assert v.approved


def test_close_without_position_rejected(rm):
    d = make_decision(action=Action.SELL, position_intent=PositionIntent.CLOSE,
                      stop_loss=None, take_profit=None)
    v = rm.evaluate(d, make_account(open_positions=()), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.INCONSISTENT_STATE


# --------------------------------------------------------------- confidence
def test_low_confidence_rejected(rm):
    v = rm.evaluate(make_decision(confidence=D("0.5")), make_account(), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.LOW_CONFIDENCE


# --------------------------------------------------------------- stop loss
def test_missing_stop_loss_rejected(rm):
    v = rm.evaluate(make_decision(stop_loss=None), make_account(), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.MISSING_STOP_LOSS


def test_long_stop_above_entry_rejected(rm):
    v = rm.evaluate(make_decision(stop_loss=ENTRY + D("500")), make_account(), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.INVALID_STOP_LOSS


def test_short_stop_below_entry_rejected(rm):
    d = make_decision(action=Action.SELL, position_intent=PositionIntent.OPEN_SHORT,
                      stop_loss=ENTRY - D("500"))
    v = rm.evaluate(d, make_account(), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.INVALID_STOP_LOSS


def test_short_open_with_valid_stop_approved(rm):
    d = make_decision(action=Action.SELL, position_intent=PositionIntent.OPEN_SHORT,
                      stop_loss=ENTRY + D("1000"))
    v = rm.evaluate(d, make_account(), make_market(), NOW)
    assert v.approved


def test_stop_too_close_rejected(rm):
    # 0.2% < min 0.3%
    v = rm.evaluate(make_decision(stop_loss=ENTRY - D("200")), make_account(), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.STOP_DISTANCE_OUT_OF_BOUNDS


def test_stop_too_far_rejected(rm):
    # 10% > max 5%
    v = rm.evaluate(make_decision(stop_loss=ENTRY - D("10000")), make_account(), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.STOP_DISTANCE_OUT_OF_BOUNDS


# --------------------------------------------------------------- halts
def test_daily_loss_limit_blocks_open(rm):
    v = rm.evaluate(make_decision(), make_account(equity_usdc=D("960")), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.DAILY_LOSS_LIMIT


def test_max_drawdown_blocks_open(rm):
    acct = make_account(equity_usdc=D("700"), day_start_equity_usdc=D("700"))
    v = rm.evaluate(make_decision(), acct, make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.MAX_DRAWDOWN


# --------------------------------------------------------------- frequency
def test_max_trades_per_day_rejected(rm):
    v = rm.evaluate(make_decision(), make_account(trades_today=10), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.MAX_TRADES_PER_DAY


def test_cooldown_active_rejected(rm):
    acct = make_account(last_trade_at=NOW - timedelta(seconds=100))
    v = rm.evaluate(make_decision(), acct, make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.COOLDOWN_ACTIVE


def test_cooldown_elapsed_allows_open(rm):
    acct = make_account(last_trade_at=NOW - timedelta(seconds=400))
    v = rm.evaluate(make_decision(), acct, make_market(), NOW)
    assert v.approved


def test_post_loss_cooldown_rejected(rm):
    acct = make_account(
        last_trade_at=None,
        last_closed_trade_was_loss=True,
        last_closed_trade_at=NOW - timedelta(seconds=100),
    )
    v = rm.evaluate(make_decision(), acct, make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.POST_LOSS_COOLDOWN


# --------------------------------------------------------------- positions
def test_max_open_positions_rejected(rm):
    acct = make_account(open_positions=(make_position(),))
    v = rm.evaluate(make_decision(), acct, make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.MAX_OPEN_POSITIONS


def test_add_without_position_rejected(config):
    # An ADD with no existing position must never execute (regardless of pyramiding).
    rm = RiskManager(config.model_copy(update={"allow_add": True}))
    d = make_decision(position_intent=PositionIntent.ADD)
    v = rm.evaluate(d, make_account(open_positions=()), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason in (RejectReason.INCONSISTENT_STATE, RejectReason.MAX_OPEN_POSITIONS)


# --------------------------------------------------------------- market filters
def test_high_volatility_rejected(rm):
    v = rm.evaluate(make_decision(), make_account(), make_market(atr=D("4000")), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.VOLATILITY_FILTER


def test_wide_spread_rejected(rm):
    v = rm.evaluate(make_decision(), make_account(), make_market(spread_bps=D("10")), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.SPREAD_FILTER


def test_extreme_funding_rejected(rm):
    v = rm.evaluate(make_decision(), make_account(), make_market(funding_rate=D("0.002")), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.FUNDING_FILTER


def test_negative_extreme_funding_rejected(rm):
    v = rm.evaluate(make_decision(), make_account(), make_market(funding_rate=D("-0.002")), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.FUNDING_FILTER


# --------------------------------------------------------------- budget / sizing
def test_risk_budget_exhausted_rejected(rm):
    v = rm.evaluate(make_decision(), make_account(risk_deployed_today_usdc=D("30")), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.RISK_BUDGET_EXHAUSTED


def test_dust_trade_rejected(rm):
    # Model requests below min order notional.
    v = rm.evaluate(make_decision(notional_usdc=D("5")), make_account(), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.SIZE_TOO_SMALL


# --------------------------------------------------------------- fail-closed
def test_invalid_state_rejected(rm):
    v = rm.evaluate(make_decision(), make_account(equity_usdc=D("0")), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.INCONSISTENT_STATE


# --------------------------------------------------------------- reject mode
def test_reject_mode_blocks_excess_leverage(config: RiskConfig):
    strict = config.model_copy(update={"clamp_instead_of_reject": False})
    rm = RiskManager(strict)
    # notional kept under the cap so the leverage rule is what trips.
    v = rm.evaluate(make_decision(leverage=10, notional_usdc=D("100")), make_account(), make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.LEVERAGE_TOO_HIGH


# --------------------------------------------------------------- determinism
def test_evaluation_is_deterministic(rm):
    d, a, m = make_decision(), make_account(), make_market()
    v1 = rm.evaluate(d, a, m, NOW)
    v2 = rm.evaluate(d, a, m, NOW)
    assert v1.model_dump() == v2.model_dump()


# --------------------------------------------------------------- side helper
def test_add_rejected_when_pyramiding_disabled(rm):
    # Default config has allow_add=False -> ADD must be rejected.
    acct = make_account(open_positions=(make_position(side=Side.SHORT),))
    d = make_decision(action=Action.BUY, position_intent=PositionIntent.ADD,
                      stop_loss=ENTRY + D("1000"))
    v = rm.evaluate(d, acct, make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.MAX_OPEN_POSITIONS


def test_add_allowed_when_pyramiding_enabled(config):
    acct = make_account(open_positions=(make_position(side=Side.SHORT),))
    rm = RiskManager(config.model_copy(update={"allow_add": True}))
    d = make_decision(action=Action.BUY, position_intent=PositionIntent.ADD,
                      stop_loss=ENTRY + D("1000"))
    v = rm.evaluate(d, acct, make_market(), NOW)
    assert v.approved


def test_reopen_same_symbol_rejected(rm):
    # Already holding BTC; a fresh OPEN_LONG on BTC must be rejected.
    acct = make_account(open_positions=(make_position(),))
    v = rm.evaluate(make_decision(), acct, make_market(), NOW)
    assert not v.approved
    assert v.reject_reason == RejectReason.MAX_OPEN_POSITIONS
