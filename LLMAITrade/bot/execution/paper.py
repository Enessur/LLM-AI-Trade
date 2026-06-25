"""PaperBroker - simulates fills with fees and slippage. No real money, no network.

Deliberately NOT naive: fees and adverse slippage are modeled because they are
what quietly turn a gross-profitable strategy into a net-losing one. Single
position per symbol (MVP). Margin is modeled loosely (cash-based available
margin); this is fine for paper and gets replaced by the real venue later.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from bot.common.money import ZERO, quantize_money, quantize_size
from bot.common.types import Action, PositionIntent, Side
from bot.contracts.decision import Decision
from bot.contracts.execution import ExecutionResult
from bot.contracts.market import AccountState, MarketContext, Position
from bot.execution.base import Broker

BPS = Decimal("10000")


@dataclass
class PaperConfig:
    starting_balance_usdc: Decimal = Decimal("1000")
    taker_fee_bps: Decimal = Decimal("4.5")   # Hyperliquid-ish taker fee
    slippage_bps: Decimal = Decimal("2")      # adverse slippage on market fills


@dataclass
class PaperBroker(Broker):
    cfg: PaperConfig = field(default_factory=PaperConfig)

    def __post_init__(self) -> None:
        self.balance_usdc: Decimal = self.cfg.starting_balance_usdc
        self.position: Position | None = None
        self.trades_today: int = 0
        self.realized_pnl_today_usdc: Decimal = ZERO
        self.risk_deployed_today_usdc: Decimal = ZERO
        self.last_trade_at: datetime | None = None
        self.last_closed_trade_at: datetime | None = None
        self.last_closed_trade_was_loss: bool = False
        self.day_start_equity_usdc: Decimal = self.cfg.starting_balance_usdc
        self.high_water_mark_usdc: Decimal = self.cfg.starting_balance_usdc

    # ---------------------------------------------------------------- helpers
    def _unrealized(self, price: Decimal) -> Decimal:
        if self.position is None:
            return ZERO
        p = self.position
        if p.side == Side.LONG:
            return (price - p.entry_price) * p.size
        return (p.entry_price - price) * p.size

    def equity(self, price: Decimal) -> Decimal:
        return self.balance_usdc + self._unrealized(price)

    def new_day(self, price: Decimal) -> None:
        """Reset daily counters. Called by the orchestrator at a day boundary."""
        self.trades_today = 0
        self.realized_pnl_today_usdc = ZERO
        self.risk_deployed_today_usdc = ZERO
        self.day_start_equity_usdc = self.equity(price)

    def snapshot_account(self, mark_price: Decimal, now: datetime) -> AccountState:
        equity = self.equity(mark_price)
        self.high_water_mark_usdc = max(self.high_water_mark_usdc, equity)
        margin_used = ZERO
        if self.position is not None:
            notional = self.position.size * self.position.entry_price
            margin_used = notional / Decimal(max(self.position.leverage, 1))
        available = max(self.balance_usdc - margin_used, ZERO)
        return AccountState(
            equity_usdc=quantize_money(equity),
            balance_usdc=quantize_money(self.balance_usdc),
            available_margin_usdc=quantize_money(available),
            day_start_equity_usdc=quantize_money(self.day_start_equity_usdc),
            high_water_mark_usdc=quantize_money(self.high_water_mark_usdc),
            realized_pnl_today_usdc=quantize_money(self.realized_pnl_today_usdc),
            risk_deployed_today_usdc=quantize_money(self.risk_deployed_today_usdc),
            open_positions=(self.position,) if self.position else (),
            trades_today=self.trades_today,
            last_trade_at=self.last_trade_at,
            last_closed_trade_at=self.last_closed_trade_at,
            last_closed_trade_was_loss=self.last_closed_trade_was_loss,
        )

    # ---------------------------------------------------------------- execute
    def execute(self, decision: Decision, market: MarketContext, now: datetime) -> ExecutionResult:
        if decision.action == Action.HOLD:
            return ExecutionResult(filled=False, action=Action.HOLD, detail="hold", executed_at=now)

        if decision.position_intent in (PositionIntent.CLOSE, PositionIntent.REDUCE):
            return self._close(decision, market, now)
        return self._open_or_add(decision, market, now)

    def _fill_price(self, mid: Decimal, is_buy: bool) -> Decimal:
        slip = self.cfg.slippage_bps / BPS
        return mid * (Decimal("1") + slip) if is_buy else mid * (Decimal("1") - slip)

    def _open_or_add(self, decision: Decision, market: MarketContext, now: datetime) -> ExecutionResult:
        side = Side.LONG if decision.position_intent in (PositionIntent.OPEN_LONG,) else (
            Side.SHORT if decision.position_intent == PositionIntent.OPEN_SHORT else None
        )
        if decision.position_intent == PositionIntent.ADD:
            if self.position is None:
                return ExecutionResult(filled=False, action=decision.action, detail="ADD with no position", executed_at=now)
            side = self.position.side
        if self.position is not None and decision.position_intent in (PositionIntent.OPEN_LONG, PositionIntent.OPEN_SHORT):
            return ExecutionResult(filled=False, action=decision.action, detail="position already open", executed_at=now)
        if side is None:
            return ExecutionResult(filled=False, action=decision.action, detail="undetermined side", executed_at=now)

        is_buy = side == Side.LONG
        fill = self._fill_price(market.mid_price, is_buy)
        size = quantize_size(decision.notional_usdc / fill)
        if size <= ZERO:
            return ExecutionResult(filled=False, action=decision.action, detail="zero size", executed_at=now)
        notional = quantize_money(size * fill)
        fee = quantize_money(notional * self.cfg.taker_fee_bps / BPS)
        self.balance_usdc -= fee

        if self.position is None:
            self.position = Position(
                symbol=decision.symbol, side=side, size=size, entry_price=fill,
                leverage=decision.leverage, stop_loss=decision.stop_loss,
                take_profit=decision.take_profit, opened_at=now,
            )
        else:  # ADD - weighted average entry
            old = self.position
            new_size = old.size + size
            avg_entry = (old.entry_price * old.size + fill * size) / new_size
            self.position = old.model_copy(update={"size": new_size, "entry_price": avg_entry})

        self.trades_today += 1
        self.last_trade_at = now
        self.risk_deployed_today_usdc += decision.risk_usdc
        return ExecutionResult(
            filled=True, action=decision.action, order_id=uuid.uuid4().hex, side=side,
            fill_price=fill, size=size, notional_usdc=notional, fee_usdc=fee,
            detail=f"{decision.position_intent.value} filled", executed_at=now,
        )

    def process_protective_orders(self, mark_price: Decimal, now: datetime) -> ExecutionResult | None:
        if self.position is None:
            return None
        p = self.position
        hit: Decimal | None = None
        reason = ""
        if p.side == Side.LONG:
            if p.stop_loss is not None and mark_price <= p.stop_loss:
                hit, reason = p.stop_loss, "stop_loss"
            elif p.take_profit is not None and mark_price >= p.take_profit:
                hit, reason = p.take_profit, "take_profit"
        else:  # SHORT
            if p.stop_loss is not None and mark_price >= p.stop_loss:
                hit, reason = p.stop_loss, "stop_loss"
            elif p.take_profit is not None and mark_price <= p.take_profit:
                hit, reason = p.take_profit, "take_profit"
        if hit is None:
            return None

        gross = (hit - p.entry_price) * p.size if p.side == Side.LONG else (p.entry_price - hit) * p.size
        notional = quantize_money(p.size * hit)
        fee = quantize_money(notional * self.cfg.taker_fee_bps / BPS)
        realized = quantize_money(gross - fee)
        self.balance_usdc += realized
        self.realized_pnl_today_usdc += realized
        closed_size = p.size
        self.position = None
        self.trades_today += 1
        self.last_trade_at = now
        self.last_closed_trade_at = now
        self.last_closed_trade_was_loss = realized < ZERO
        return ExecutionResult(
            filled=True,
            action=Action.SELL if p.side == Side.LONG else Action.BUY,
            order_id=uuid.uuid4().hex, side=p.side, fill_price=hit, size=closed_size,
            notional_usdc=notional, fee_usdc=fee, realized_pnl_usdc=realized,
            detail=f"protective {reason}", executed_at=now,
        )

    def _close(self, decision: Decision, market: MarketContext, now: datetime) -> ExecutionResult:
        if self.position is None:
            return ExecutionResult(filled=False, action=decision.action, detail="no position to close", executed_at=now)
        p = self.position
        is_buy = p.side == Side.SHORT  # closing a short = buy
        fill = self._fill_price(market.mid_price, is_buy)

        if decision.position_intent == PositionIntent.REDUCE and decision.notional_usdc > ZERO:
            close_size = min(quantize_size(decision.notional_usdc / fill), p.size)
        else:
            close_size = p.size

        gross = (fill - p.entry_price) * close_size if p.side == Side.LONG else (p.entry_price - fill) * close_size
        notional = quantize_money(close_size * fill)
        fee = quantize_money(notional * self.cfg.taker_fee_bps / BPS)
        realized = quantize_money(gross - fee)

        self.balance_usdc += realized
        self.realized_pnl_today_usdc += realized
        remaining = p.size - close_size
        if remaining <= ZERO:
            self.position = None
        else:
            self.position = p.model_copy(update={"size": remaining})

        self.trades_today += 1
        self.last_trade_at = now
        self.last_closed_trade_at = now
        self.last_closed_trade_was_loss = realized < ZERO
        return ExecutionResult(
            filled=True, action=decision.action, order_id=uuid.uuid4().hex, side=p.side,
            fill_price=fill, size=close_size, notional_usdc=notional, fee_usdc=fee,
            realized_pnl_usdc=realized, detail=f"{decision.position_intent.value} filled",
            executed_at=now,
        )
