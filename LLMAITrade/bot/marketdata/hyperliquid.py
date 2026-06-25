"""Live Hyperliquid candle source (READ-ONLY). No keys, no orders - just the
public Info endpoint. Uses stdlib urllib so there is no extra dependency.

This is intentionally thin and best-effort: if the network is unavailable it
raises a clear error. The pipeline must treat any failure here as a reason to
HOLD (handled upstream in the orchestrator), never to guess.

Reference: Hyperliquid Info endpoint, type="candleSnapshot".
"""

from __future__ import annotations

import json
import urllib.request
from datetime import UTC, datetime
from decimal import Decimal

from bot.contracts.market import Candle
from bot.marketdata.base import CandleSource, MarketMeta

MAINNET_INFO = "https://api.hyperliquid.xyz/info"
TESTNET_INFO = "https://api.hyperliquid-testnet.xyz/info"

_INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}


class HyperliquidCandleSource(CandleSource):
    def __init__(self, testnet: bool = False, timeout_s: int = 20) -> None:
        self._url = TESTNET_INFO if testnet else MAINNET_INFO
        self._timeout = timeout_s

    def _post(self, payload: dict) -> object:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self._url, data=data, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=self._timeout) as resp:
            return json.loads(resp.read().decode("utf-8"), parse_float=Decimal)

    def fetch_candles(self, symbol: str, interval: str, limit: int) -> list[Candle]:
        minutes = _INTERVAL_MINUTES.get(interval)
        if minutes is None:
            raise ValueError(f"unsupported interval {interval}")
        end_ms = int(datetime.now(tz=UTC).timestamp() * 1000)
        span_ms = minutes * 60 * 1000 * (limit + 1)
        start_ms = end_ms - span_ms
        payload = {
            "type": "candleSnapshot",
            "req": {"coin": symbol, "interval": interval, "startTime": start_ms, "endTime": end_ms},
        }
        raw = self._post(payload)
        if not isinstance(raw, list):
            raise RuntimeError(f"unexpected candle response: {type(raw)}")
        candles = [self._parse(c) for c in raw]
        candles.sort(key=lambda c: c.open_time)
        return candles[-limit:] if limit else candles

    @staticmethod
    def _parse(c: dict) -> Candle:
        # Hyperliquid candle keys: t (open ms), o, h, l, c, v.
        def dec(v: object) -> Decimal:
            return v if isinstance(v, Decimal) else Decimal(str(v))

        return Candle(
            open_time=datetime.fromtimestamp(int(c["t"]) / 1000, tz=UTC),
            open=dec(c["o"]), high=dec(c["h"]), low=dec(c["l"]),
            close=dec(c["c"]), volume=dec(c["v"]),
        )

    def latest_meta(self, symbol: str) -> MarketMeta:
        # Funding/spread enrichment can be added later (metaAndAssetCtxs / l2Book).
        return MarketMeta()
