"""Broker interface. PaperBroker and (later) HyperliquidBroker both implement it,
so the orchestrator never changes when the venue changes.

CRITICAL: only ever called with an approved, risk-adjusted Decision - never a
raw LLM proposal. The orchestrator enforces that ordering.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal

from bot.contracts.decision import Decision
from bot.contracts.execution import ExecutionResult
from bot.contracts.market import AccountState, MarketContext


class Broker(ABC):
    @abstractmethod
    def snapshot_account(self, mark_price: Decimal, now: datetime) -> AccountState:
        """Account state marked-to-market at the given price."""

    @abstractmethod
    def execute(self, decision: Decision, market: MarketContext, now: datetime) -> ExecutionResult:
        """Act on an approved decision. Must be safe to call with HOLD (no-op)."""

    def process_protective_orders(
        self, mark_price: Decimal, now: datetime
    ) -> ExecutionResult | None:
        """Fire resting stop-loss / take-profit. These protect open positions
        WITHOUT any strategy/LLM input - so a position is covered even if the
        decision layer is down. Default: no protective orders."""
        return None
