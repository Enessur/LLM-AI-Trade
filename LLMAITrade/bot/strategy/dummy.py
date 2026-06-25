"""DummyStrategy - a simple deterministic trend-following rule.

This is a STAND-IN for the LLM so the whole pipeline can be tested end-to-end
without any model calls. It is not meant to be profitable; it just produces
realistic, well-formed proposals that exercise every downstream module.

Rule:
  * flat + uptrend + RSI not overbought  -> open long
  * flat + downtrend + RSI not oversold  -> open short
  * in a position whose trend flipped against it -> close
  * otherwise -> hold
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from bot.common.money import quantize_money, quantize_price
from bot.common.types import Action, PositionIntent, Side
from bot.contracts.decision import SCHEMA_VERSION, Decision, hold_decision
from bot.contracts.market import AccountState, MarketContext
from bot.features.engine import FeatureSet
from bot.strategy.base import Strategy

RSI_OVERBOUGHT = Decimal("70")
RSI_OVERSOLD = Decimal("30")
SL_PCT = Decimal("0.01")   # 1% stop
TP_PCT = Decimal("0.02")   # 2% target


class DummyStrategy(Strategy):
    def propose(
        self,
        features: FeatureSet,
        account: AccountState,
        market: MarketContext,
        now: datetime,
    ) -> Decision:
        symbol = market.symbol
        price = market.mid_price
        pos = account.position_for(symbol)

        # Manage an existing position: close if the trend turned against it.
        if pos is not None:
            if (pos.side == Side.LONG and features.trend == "down") or (
                pos.side == Side.SHORT and features.trend == "up"
            ):
                return Decision(
                    schema_version=SCHEMA_VERSION,
                    action=Action.SELL if pos.side == Side.LONG else Action.BUY,
                    symbol=symbol, confidence=Decimal("0.7"),
                    position_intent=PositionIntent.CLOSE,
                    reasoning_summary="trend flipped against open position",
                )
            return hold_decision(symbol, "holding existing position")

        # Flat: look for an entry.
        intended_notional = quantize_money(account.equity_usdc * Decimal("0.2"))
        if features.rsi is None:
            return hold_decision(symbol, "insufficient data for RSI")

        if features.trend == "up" and features.rsi < RSI_OVERBOUGHT:
            return Decision(
                schema_version=SCHEMA_VERSION, action=Action.BUY, symbol=symbol,
                confidence=Decimal("0.7"), position_intent=PositionIntent.OPEN_LONG,
                notional_usdc=intended_notional, leverage=2,
                stop_loss=quantize_price(price * (Decimal("1") - SL_PCT)),
                take_profit=quantize_price(price * (Decimal("1") + TP_PCT)),
                reasoning_summary="uptrend, RSI below overbought",
            )
        if features.trend == "down" and features.rsi > RSI_OVERSOLD:
            return Decision(
                schema_version=SCHEMA_VERSION, action=Action.SELL, symbol=symbol,
                confidence=Decimal("0.7"), position_intent=PositionIntent.OPEN_SHORT,
                notional_usdc=intended_notional, leverage=2,
                stop_loss=quantize_price(price * (Decimal("1") + SL_PCT)),
                take_profit=quantize_price(price * (Decimal("1") - TP_PCT)),
                reasoning_summary="downtrend, RSI above oversold",
            )
        return hold_decision(symbol, "no entry condition met")
