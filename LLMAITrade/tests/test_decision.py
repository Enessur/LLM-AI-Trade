from decimal import Decimal

from bot.common.types import Action, PositionIntent
from bot.contracts.decision import hold_decision, parse_decision

VALID_JSON = """
{
  "schema_version": "1.0",
  "action": "BUY",
  "symbol": "btc",
  "confidence": 0.72,
  "position_intent": "OPEN_LONG",
  "notional_usdc": 25,
  "risk_usdc": 2.5,
  "leverage": 2,
  "stop_loss": 65400,
  "take_profit": 66800,
  "time_in_force": "GTC",
  "reasoning_summary": "trend bullish"
}
"""


def test_parse_valid_json_uses_decimal_and_uppercases_symbol():
    res = parse_decision(VALID_JSON)
    assert res.ok
    d = res.decision
    assert d.action == Action.BUY
    assert d.symbol == "BTC"
    # JSON float 0.72 must become an exact Decimal, not a binary float.
    assert d.confidence == Decimal("0.72")
    assert isinstance(d.notional_usdc, Decimal)


def test_extra_field_rejected():
    res = parse_decision({**_valid_dict(), "sneaky_field": "drop tables"})
    assert not res.ok


def test_hold_must_pair_with_none_intent():
    res = parse_decision({**_valid_dict(), "action": "HOLD", "position_intent": "OPEN_LONG"})
    assert not res.ok


def test_buy_cannot_have_none_intent():
    res = parse_decision({**_valid_dict(), "action": "BUY", "position_intent": "NONE"})
    assert not res.ok


def test_confidence_out_of_range_rejected():
    res = parse_decision({**_valid_dict(), "confidence": 1.5})
    assert not res.ok


def test_negative_notional_rejected():
    res = parse_decision({**_valid_dict(), "notional_usdc": -5})
    assert not res.ok


def test_zero_leverage_rejected():
    res = parse_decision({**_valid_dict(), "leverage": 0})
    assert not res.ok


def test_invalid_json_returns_not_ok_without_raising():
    res = parse_decision("{not valid json")
    assert not res.ok
    assert res.decision is None


def test_non_object_json_rejected():
    res = parse_decision("[1, 2, 3]")
    assert not res.ok


def test_hold_decision_helper():
    d = hold_decision("BTC", "api timeout")
    assert d.action == Action.HOLD
    assert d.position_intent == PositionIntent.NONE


def _valid_dict() -> dict:
    return {
        "schema_version": "1.0",
        "action": "BUY",
        "symbol": "BTC",
        "confidence": 0.72,
        "position_intent": "OPEN_LONG",
        "notional_usdc": 25,
        "risk_usdc": 2.5,
        "leverage": 2,
        "stop_loss": 65400,
        "take_profit": 66800,
        "time_in_force": "GTC",
        "reasoning_summary": "trend bullish",
    }
