"""Feature engine: turns raw candles into a compact, readable FeatureSet.

This is the "summarized market context" the decision layer consumes instead of
raw OHLCV. Regime/trend labels are computed here so the decision layer does not
have to interpret indicators itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from bot.common.money import ZERO
from bot.contracts.market import Candle
from bot.features.indicators import atr, ema_last, macd, rsi, volume_ratio


@dataclass(frozen=True)
class FeatureSet:
    price: Decimal
    rsi: Decimal | None
    ema_fast: Decimal | None
    ema_slow: Decimal | None
    ema_long: Decimal | None
    macd_line: Decimal | None
    macd_signal: Decimal | None
    macd_hist: Decimal | None
    atr: Decimal | None
    atr_pct: Decimal | None
    volume_ratio: Decimal | None
    volume_spike: bool
    trend: str   # "up" | "down" | "flat"
    regime: str  # "trend" | "range"
    high_vol: bool


@dataclass(frozen=True)
class FeatureConfig:
    ema_fast: int = 20
    ema_slow: int = 50
    ema_long: int = 200
    rsi_period: int = 14
    atr_period: int = 14
    volume_lookback: int = 20
    volume_spike_mult: Decimal = Decimal("2.0")
    high_vol_atr_pct: Decimal = Decimal("0.03")


def build_features(candles: list[Candle], cfg: FeatureConfig | None = None) -> FeatureSet:
    if not candles:
        raise ValueError("cannot build features from empty candles")
    cfg = cfg or FeatureConfig()

    closes = [c.close for c in candles]
    highs = [c.high for c in candles]
    lows = [c.low for c in candles]
    volumes = [c.volume for c in candles]
    price = closes[-1]

    ema_f = ema_last(closes, cfg.ema_fast)
    ema_s = ema_last(closes, cfg.ema_slow)
    ema_l = ema_last(closes, cfg.ema_long)
    macd_vals = macd(closes)
    atr_val = atr(highs, lows, closes, cfg.atr_period)
    atr_pct = (atr_val / price) if (atr_val is not None and price > ZERO) else None
    vr = volume_ratio(volumes, cfg.volume_lookback)

    trend = _trend(price, ema_f, ema_s)
    high_vol = atr_pct is not None and atr_pct > cfg.high_vol_atr_pct
    regime = "trend" if trend != "flat" else "range"

    return FeatureSet(
        price=price,
        rsi=rsi(closes, cfg.rsi_period),
        ema_fast=ema_f,
        ema_slow=ema_s,
        ema_long=ema_l,
        macd_line=macd_vals[0] if macd_vals else None,
        macd_signal=macd_vals[1] if macd_vals else None,
        macd_hist=macd_vals[2] if macd_vals else None,
        atr=atr_val,
        atr_pct=atr_pct,
        volume_ratio=vr,
        volume_spike=vr is not None and vr >= cfg.volume_spike_mult,
        trend=trend,
        regime=regime,
        high_vol=high_vol,
    )


def _trend(price: Decimal, ema_fast: Decimal | None, ema_slow: Decimal | None) -> str:
    if ema_fast is None or ema_slow is None:
        return "flat"
    if ema_fast > ema_slow and price >= ema_fast:
        return "up"
    if ema_fast < ema_slow and price <= ema_fast:
        return "down"
    return "flat"
