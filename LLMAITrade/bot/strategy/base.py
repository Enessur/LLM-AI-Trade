"""Strategy interface = the seam where decisions come from.

The DummyStrategy (rule-based, deterministic) implements it now. Later, the LLM
Decision Engine implements the SAME interface: it builds a prompt, calls the
provider, parses JSON, and returns a Decision (or a fail-safe HOLD). The
orchestrator, Risk Manager, broker, and recorder never change.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from bot.contracts.decision import Decision
from bot.contracts.market import AccountState, MarketContext
from bot.features.engine import FeatureSet


class Strategy(ABC):
    @abstractmethod
    def propose(
        self,
        features: FeatureSet,
        account: AccountState,
        market: MarketContext,
        now: datetime,
    ) -> Decision:
        """Return a proposed Decision. Must be a well-formed Decision; on any
        internal failure, return a HOLD (never raise into the pipeline)."""
