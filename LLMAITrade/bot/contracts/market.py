"""Account + market state passed to the Risk Manager.

Produced by the Market Data Collector / Paper Broker. For the safety core these
are plain immutable data the Risk Manager reads. It never mutates them and never
makes external calls.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from bot.common.money import ZERO
from bot.common.types import Side


class Candle(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    side: Side
    size: Decimal
    entry_price: Decimal
    unrealized_pnl_usdc: Decimal = ZERO
    leverage: int = 1
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    opened_at: datetime | None = None


class AccountState(BaseModel):
    """Snapshot of the account at the start of a tick."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    equity_usdc: Decimal
    balance_usdc: Decimal
    available_margin_usdc: Decimal
    day_start_equity_usdc: Decimal
    high_water_mark_usdc: Decimal
    realized_pnl_today_usdc: Decimal = ZERO
    risk_deployed_today_usdc: Decimal = ZERO
    open_positions: tuple[Position, ...] = ()
    trades_today: int = 0
    last_trade_at: datetime | None = None
    last_closed_trade_at: datetime | None = None
    last_closed_trade_was_loss: bool = False

    def position_for(self, symbol: str) -> Position | None:
        for p in self.open_positions:
            if p.symbol == symbol:
                return p
        return None


class MarketContext(BaseModel):
    """Live market snapshot: entry reference + market-condition filters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    timestamp: datetime
    mid_price: Decimal
    atr: Decimal
    spread_bps: Decimal = ZERO
    funding_rate: Decimal = ZERO

    @property
    def atr_pct(self) -> Decimal:
        if self.mid_price <= ZERO:
            return ZERO
        return self.atr / self.mid_price
