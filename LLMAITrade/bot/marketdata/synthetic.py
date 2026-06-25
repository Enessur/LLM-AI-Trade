"""Deterministic synthetic candle source for tests and offline demos.

Seeded RNG -> identical candles every run, so the whole pipeline is reproducible
without touching the network. Supports an optional trend drift so we can produce
data that a trend-following dummy strategy will actually act on.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from decimal import Decimal

from bot.contracts.market import Candle
from bot.marketdata.base import CandleSource, MarketMeta


class SyntheticCandleSource(CandleSource):
    def __init__(
        self,
        seed: int = 42,
        base_price: Decimal = Decimal("100000"),
        n: int = 300,
        drift_bps_per_bar: Decimal = Decimal("0"),
        vol_bps: Decimal = Decimal("40"),
        spread_bps: Decimal = Decimal("1"),
        funding_rate: Decimal = Decimal("0"),
    ) -> None:
        self._seed = seed
        self._base = base_price
        self._n = n
        self._drift = drift_bps_per_bar
        self._vol = vol_bps
        self._meta = MarketMeta(spread_bps=spread_bps, funding_rate=funding_rate)

    def fetch_candles(self, symbol: str, interval: str, limit: int) -> list[Candle]:
        rng = random.Random(self._seed)
        n = min(self._n, limit) if limit else self._n
        price = self._base
        t0 = datetime(2026, 1, 1)
        candles: list[Candle] = []
        for i in range(n):
            drift = price * (self._drift / Decimal("10000"))
            shock = price * (Decimal(str(rng.gauss(0, 1))) * self._vol / Decimal("10000"))
            close = price + drift + shock
            if close <= 0:
                close = price
            high = max(price, close) * (Decimal("1") + Decimal(str(abs(rng.gauss(0, 0.0005)))))
            low = min(price, close) * (Decimal("1") - Decimal(str(abs(rng.gauss(0, 0.0005)))))
            vol = Decimal(str(abs(rng.gauss(100, 30))))
            candles.append(Candle(
                open_time=t0 + timedelta(minutes=5 * i),
                open=price, high=high, low=low, close=close, volume=vol,
            ))
            price = close
        return candles

    def latest_meta(self, symbol: str) -> MarketMeta:
        return self._meta
