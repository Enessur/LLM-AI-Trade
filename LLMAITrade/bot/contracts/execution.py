"""ExecutionResult - the outcome of (attempting to) act on an approved decision."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from bot.common.money import ZERO
from bot.common.types import Action, Side


class ExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    filled: bool
    action: Action
    order_id: str | None = None          # client order id (cloid) for idempotency
    side: Side | None = None
    fill_price: Decimal | None = None
    size: Decimal = ZERO
    notional_usdc: Decimal = ZERO
    fee_usdc: Decimal = ZERO
    realized_pnl_usdc: Decimal = ZERO
    detail: str = ""
    executed_at: datetime | None = None
