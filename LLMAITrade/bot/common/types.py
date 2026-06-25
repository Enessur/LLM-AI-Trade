"""Shared enums used across contracts. Keep these stable — everything depends on them."""

from __future__ import annotations

from enum import Enum


class Action(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class PositionIntent(str, Enum):
    OPEN_LONG = "OPEN_LONG"
    OPEN_SHORT = "OPEN_SHORT"
    ADD = "ADD"          # increase existing position (risk-increasing)
    REDUCE = "REDUCE"    # partially close (risk-reducing)
    CLOSE = "CLOSE"      # fully close (risk-reducing)
    NONE = "NONE"        # pairs with HOLD


class Side(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class TimeInForce(str, Enum):
    GTC = "GTC"
    IOC = "IOC"


class RejectReason(str, Enum):
    """Every rejection carries one of these. Logged for full auditability."""

    NONE = "NONE"
    INCONSISTENT_INTENT = "INCONSISTENT_INTENT"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    MISSING_STOP_LOSS = "MISSING_STOP_LOSS"
    INVALID_STOP_LOSS = "INVALID_STOP_LOSS"
    MISSING_TAKE_PROFIT = "MISSING_TAKE_PROFIT"
    STOP_DISTANCE_OUT_OF_BOUNDS = "STOP_DISTANCE_OUT_OF_BOUNDS"
    DAILY_LOSS_LIMIT = "DAILY_LOSS_LIMIT"
    MAX_DRAWDOWN = "MAX_DRAWDOWN"
    MAX_OPEN_POSITIONS = "MAX_OPEN_POSITIONS"
    MAX_TRADES_PER_DAY = "MAX_TRADES_PER_DAY"
    LEVERAGE_TOO_HIGH = "LEVERAGE_TOO_HIGH"
    NOTIONAL_TOO_HIGH = "NOTIONAL_TOO_HIGH"
    COOLDOWN_ACTIVE = "COOLDOWN_ACTIVE"
    POST_LOSS_COOLDOWN = "POST_LOSS_COOLDOWN"
    VOLATILITY_FILTER = "VOLATILITY_FILTER"
    SPREAD_FILTER = "SPREAD_FILTER"
    FUNDING_FILTER = "FUNDING_FILTER"
    RISK_BUDGET_EXHAUSTED = "RISK_BUDGET_EXHAUSTED"
    SIZE_TOO_SMALL = "SIZE_TOO_SMALL"
    INSUFFICIENT_MARGIN = "INSUFFICIENT_MARGIN"
    INCONSISTENT_STATE = "INCONSISTENT_STATE"  # fail-closed: could not verify state


# Intent categories drive the risk gauntlet:
# risk-increasing intents face the full set of checks; risk-reducing intents are
# allowed even under halt conditions (you must always be able to de-risk).
RISK_INCREASING_INTENTS = frozenset({PositionIntent.OPEN_LONG, PositionIntent.OPEN_SHORT, PositionIntent.ADD})
RISK_REDUCING_INTENTS = frozenset({PositionIntent.REDUCE, PositionIntent.CLOSE})
