"""CandleSource interface + market metadata.

The synthetic source (tests/demo), a replay source, and the live Hyperliquid
source all implement this. The pipeline depends only on the interface, so we can
develop and test the whole bot with zero network access.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from bot.common.money import ZERO
from bot.contracts.market import Candle


@dataclass(frozen=True)
class MarketMeta:
    """Venue-side context not derivable from candles alone."""

    spread_bps: Decimal = ZERO
    funding_rate: Decimal = ZERO


class CandleSource(ABC):
    @abstractmethod
    def fetch_candles(self, symbol: str, interval: str, limit: int) -> list[Candle]:
        """Return up to `limit` most recent closed candles, oldest first."""

    def latest_meta(self, symbol: str) -> MarketMeta:
        """Spread/funding. Default zeros; live sources override."""
        return MarketMeta()
