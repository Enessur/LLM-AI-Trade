"""MultiPaperBroker - paper broker holding one position PER symbol (a portfolio).

Differences from the single-symbol PaperBroker:
  * positions is a dict keyed by symbol; up to N concurrent positions.
  * equity/margin are portfolio-wide and need a price map for all symbols.
  * cooldown timestamps are tracked PER symbol, so a trade in BTC does not put
    ETH on cooldown. Daily counters (trades, risk budget, loss) stay portfolio-wide.

snapshot_account(prices, now, symbol) returns an AccountState where the cooldown
fields reflect that one symbol, while open_positions/counters are portfolio-wide.
This lets the unchanged Risk Manager enforce per-symbol cooldown AND portfolio
limits (max_open_positions, daily loss) at the same time.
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

BPS = Decimal("10000")


@dataclass
class MultiPaperConfig:
    starting_balance_usdc: Decimal = Decimal("1000")
    taker_fee_bps: Decimal = Decimal("4.5")
    slippage_bps: Decimal = Decimal("2")


@dataclass
class MultiPaperBroker:
    cfg: MultiPaperConfig = field(default_factory=MultiPaperConfig)

    def __post_init__(self) -> None:
        self.balance_usdc: Decimal = self.cfg.starting_balance_usdc
        self.positions: dict[str, Position] = {}
        self.trades_today: int = 0
        self.realized_pnl_today_usdc: Decimal = ZERO
        self.risk_deployed_today_usdc: Decimal = ZERO
        self.day_start_equity_usdc: Decimal = self.cfg.starting_balance_usdc
        self.high_water_mark_usdc: Decimal = self.cfg.starting_balance_usdc
        self._last_trade_at: dict[str, datetime] = {}
        self._last_closed_at: dict[str, datetime] = {}
        self._last_closed_loss: dict[str, bool] = {}

    # ---------------------------------------------------------------- equity
    def _unrealized(self, pos: Position, price: Decimal) -> Decimal:
        if pos.side == Side.LONG:
            return (price - pos.entry_price) * pos.size
        return (pos.entry_price - price) * pos.size

    def equity(self, prices: dict[str, Decimal]) -> Decimal:
        total = self.balance_usdc
        for sym, pos in self.positions.items():
            px = prices.get(sym, pos.entry_price)
            total += self._unrealized(pos, px)
        return total

    def _margin_used(self) -> Decimal:
        used = ZERO
        for pos in self.positions.values():
            used += (pos.size * pos.entry_price) / Decimal(max(pos.leverage, 1))
        return used

    def new_day(self, prices: dict[str, Decimal]) -> None:
        self.trades_today = 0
        self.realized_pnl_today_usdc = ZERO
        self.risk_deployed_today_usdc = ZERO
        self.day_start_equity_usdc = self.equity(prices)

    def snapshot_account(
        self, prices: dict[str, Decimal], now: datetime, symbol: str | None = None
    ) -> AccountState:
        eq = self.equity(prices)
        self.high_water_mark_usdc = max(self.high_water_mark_usdc, eq)
        available = max(self.balance_usdc - self._margin_used(), ZERO)
        return AccountState(
            equity_usdc=quantize_money(eq),
            balance_usdc=quantize_money(self.balance_usdc),
            available_margin_usdc=quantize_money(available),
            day_start_equity_usdc=quantize_money(self.day_start_equity_usdc),
            high_water_mark_usdc=quantize_money(self.high_water_mark_usdc),
            realized_pnl_today_usdc=quantize_money(self.realized_pnl_today_usdc),
            risk_deployed_today_usdc=quantize_money(self.risk_deployed_today_usdc),
            open_positions=tuple(self.positions.values()),
            trades_today=self.trades_today,
            last_trade_at=self._last_trade_at.get(symbol) if symbol else None,
            last_closed_trade_at=self._last_closed_at.get(symbol) if symbol else None,
            last_closed_trade_was_loss=self._last_closed_loss.get(symbol, False) if symbol else False,
        )

    # ---------------------------------------------------------------- trading
    def _fill_price(self, mid: Decimal, is_buy: bool) -> Decimal:
        slip = self.cfg.slippage_bps / BPS
        return mid * (Decimal("1") + slip) if is_buy else mid * (Decimal("1") - slip)

    def execute(self, decision: Decision, market: MarketContext, now: datetime) -> ExecutionResult:
        if decision.action == Action.HOLD:
            return ExecutionResult(filled=False, action=Action.HOLD, detail="hold", executed_at=now)
        if decision.position_intent in (PositionIntent.CLOSE, PositionIntent.REDUCE):
            return self._close(decision, market, now)
        return self._open_or_add(decision, market, now)

    def _open_or_add(self, decision: Decision, market: MarketContext, now: datetime) -> ExecutionResult:
        sym = market.symbol
        existing = self.positions.get(sym)
        if decision.position_intent == PositionIntent.ADD:
            if existing is None:
                return ExecutionResult(filled=False, action=decision.action, detail="ADD without position", executed_at=now)
            side = existing.side
        else:
            if existing is not None:
                return ExecutionResult(filled=False, action=decision.action, detail="position already open", executed_at=now)
            side = Side.LONG if decision.position_intent == PositionIntent.OPEN_LONG else Side.SHORT

        is_buy = side == Side.LONG
        fill = self._fill_price(market.mid_price, is_buy)
        size = quantize_size(decision.notional_usdc / fill)
        if size <= ZERO:
            return ExecutionResult(filled=False, action=decision.action, detail="zero size", executed_at=now)
        notional = quantize_money(size * fill)
        fee = quantize_money(notional * self.cfg.taker_fee_bps / BPS)
        self.balance_usdc -= fee

        if existing is None:
            self.positions[sym] = Position(
                symbol=sym, side=side, size=size, entry_price=fill, leverage=decision.leverage,
                stop_loss=decision.stop_loss, take_profit=decision.take_profit, opened_at=now,
            )
        else:
            new_size = existing.size + size
            avg = (existing.entry_price * existing.size + fill * size) / new_size
            self.positions[sym] = existing.model_copy(update={"size": new_size, "entry_price": avg})

        self.trades_today += 1
        self._last_trade_at[sym] = now
        self.risk_deployed_today_usdc += decision.risk_usdc
        return ExecutionResult(
            filled=True, action=decision.action, order_id=uuid.uuid4().hex, side=side,
            fill_price=fill, size=size, notional_usdc=notional, fee_usdc=fee,
            detail=f"{decision.position_intent.value} filled", executed_at=now,
        )

    def _close(self, decision: Decision, market: MarketContext, now: datetime) -> ExecutionResult:
        sym = market.symbol
        pos = self.positions.get(sym)
        if pos is None:
            return ExecutionResult(filled=False, action=decision.action, detail="no position", executed_at=now)
        is_buy = pos.side == Side.SHORT
        fill = self._fill_price(market.mid_price, is_buy)
        if decision.position_intent == PositionIntent.REDUCE and decision.notional_usdc > ZERO:
            close_size = min(quantize_size(decision.notional_usdc / fill), pos.size)
        else:
            close_size = pos.size

        gross = (fill - pos.entry_price) * close_size if pos.side == Side.LONG else (pos.entry_price - fill) * close_size
        notional = quantize_money(close_size * fill)
        fee = quantize_money(notional * self.cfg.taker_fee_bps / BPS)
        realized = quantize_money(gross - fee)
        self.balance_usdc += realized
        self.realized_pnl_today_usdc += realized

        remaining = pos.size - close_size
        if remaining <= ZERO:
            del self.positions[sym]
        else:
            self.positions[sym] = pos.model_copy(update={"size": remaining})

        self.trades_today += 1
        self._last_trade_at[sym] = now
        self._last_closed_at[sym] = now
        self._last_closed_loss[sym] = realized < ZERO
        return ExecutionResult(
            filled=True, action=decision.action, order_id=uuid.uuid4().hex, side=pos.side,
            fill_price=fill, size=close_size, notional_usdc=notional, fee_usdc=fee,
            realized_pnl_usdc=realized, detail=f"{decision.position_intent.value} filled", executed_at=now,
        )

    def process_protective_orders(self, symbol: str, mark_price: Decimal, now: datetime) -> ExecutionResult | None:
        pos = self.positions.get(symbol)
        if pos is None:
            return None
        hit: Decimal | None = None
        reason = ""
        if pos.side == Side.LONG:
            if pos.stop_loss is not None and mark_price <= pos.stop_loss:
                hit, reason = pos.stop_loss, "stop_loss"
            elif pos.take_profit is not None and mark_price >= pos.take_profit:
                hit, reason = pos.take_profit, "take_profit"
        else:
            if pos.stop_loss is not None and mark_price >= pos.stop_loss:
                hit, reason = pos.stop_loss, "stop_loss"
            elif pos.take_profit is not None and mark_price <= pos.take_profit:
                hit, reason = pos.take_profit, "take_profit"
        if hit is None:
            return None

        gross = (hit - pos.entry_price) * pos.size if pos.side == Side.LONG else (pos.entry_price - hit) * pos.size
        notional = quantize_money(pos.size * hit)
        fee = quantize_money(notional * self.cfg.taker_fee_bps / BPS)
        realized = quantize_money(gross - fee)
        self.balance_usdc += realized
        self.realized_pnl_today_usdc += realized
        size = pos.size
        del self.positions[symbol]
        self.trades_today += 1
        self._last_trade_at[symbol] = now
        self._last_closed_at[symbol] = now
        self._last_closed_loss[symbol] = realized < ZERO
        return ExecutionResult(
            filled=True, action=Action.SELL if pos.side == Side.LONG else Action.BUY,
            order_id=uuid.uuid4().hex, side=pos.side, fill_price=hit, size=size,
            notional_usdc=notional, fee_usdc=fee, realized_pnl_usdc=realized,
            detail=f"protective {reason}", executed_at=now,
        )
