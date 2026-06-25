"""Pure technical-indicator functions. No I/O, no state, Decimal throughout.

These produce the summarized market context the decision layer reads instead of
raw candles. Everything here is deterministic and unit-tested. EMA is seeded
with the first value (running EMA) - good enough for signals; we are not trying
to match a specific charting platform tick-for-tick.
"""

from __future__ import annotations

from decimal import Decimal

from bot.common.money import ZERO

ONE = Decimal("1")
HUNDRED = Decimal("100")


def ema_series(values: list[Decimal], period: int) -> list[Decimal]:
    if period < 1:
        raise ValueError("period must be >= 1")
    if not values:
        return []
    k = Decimal(2) / Decimal(period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (ONE - k))
    return out


def ema_last(values: list[Decimal], period: int) -> Decimal | None:
    if len(values) < period:
        return None
    return ema_series(values, period)[-1]


def rsi(closes: list[Decimal], period: int = 14) -> Decimal | None:
    """Wilder's RSI. Returns None until there are > period closes."""
    if len(closes) <= period:
        return None
    gains: list[Decimal] = []
    losses: list[Decimal] = []
    for prev, cur in zip(closes[:-1], closes[1:]):
        diff = cur - prev
        gains.append(diff if diff > ZERO else ZERO)
        losses.append(-diff if diff < ZERO else ZERO)

    avg_gain = sum(gains[:period], ZERO) / Decimal(period)
    avg_loss = sum(losses[:period], ZERO) / Decimal(period)
    # Wilder smoothing for the rest.
    for g, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * Decimal(period - 1) + g) / Decimal(period)
        avg_loss = (avg_loss * Decimal(period - 1) + loss) / Decimal(period)

    if avg_loss == ZERO:
        return HUNDRED
    rs = avg_gain / avg_loss
    return HUNDRED - (HUNDRED / (ONE + rs))


def macd(
    closes: list[Decimal], fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[Decimal, Decimal, Decimal] | None:
    """Returns (macd_line, signal_line, histogram) using the last values."""
    if len(closes) < slow:
        return None
    fast_s = ema_series(closes, fast)
    slow_s = ema_series(closes, slow)
    macd_line = [f - s for f, s in zip(fast_s, slow_s)]
    signal_s = ema_series(macd_line, signal)
    line = macd_line[-1]
    sig = signal_s[-1]
    return (line, sig, line - sig)


def atr(
    highs: list[Decimal], lows: list[Decimal], closes: list[Decimal], period: int = 14
) -> Decimal | None:
    """Wilder's ATR. Returns None until there are > period candles."""
    n = len(closes)
    if not (len(highs) == len(lows) == n) or n <= period:
        return None
    trs: list[Decimal] = []
    for i in range(1, n):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        trs.append(tr)
    atr_val = sum(trs[:period], ZERO) / Decimal(period)
    for tr in trs[period:]:
        atr_val = (atr_val * Decimal(period - 1) + tr) / Decimal(period)
    return atr_val


def volume_ratio(volumes: list[Decimal], lookback: int = 20) -> Decimal | None:
    """Last volume relative to the average of the prior `lookback` bars."""
    if len(volumes) <= lookback:
        return None
    window = volumes[-(lookback + 1):-1]
    avg = sum(window, ZERO) / Decimal(len(window))
    if avg == ZERO:
        return None
    return volumes[-1] / avg
