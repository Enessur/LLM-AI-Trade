from decimal import Decimal

from bot.features.indicators import atr, ema_last, ema_series, macd, rsi, volume_ratio


def D(v):
    return Decimal(str(v))


def test_ema_series_length_and_seed():
    vals = [D(1), D(2), D(3), D(4)]
    s = ema_series(vals, 2)
    assert len(s) == 4
    assert s[0] == D(1)  # seeded with first value


def test_ema_last_none_when_insufficient():
    assert ema_last([D(1), D(2)], 5) is None


def test_ema_tracks_constant_series():
    # EMA of a constant series is that constant.
    assert ema_last([D(50)] * 10, 5) == D(50)


def test_rsi_all_gains_is_100():
    closes = [D(i) for i in range(1, 30)]  # strictly increasing
    r = rsi(closes, 14)
    assert r == Decimal("100")


def test_rsi_none_when_insufficient():
    assert rsi([D(1), D(2), D(3)], 14) is None


def test_rsi_midrange_for_choppy_series():
    closes = []
    base = 100
    for i in range(40):
        base += 1 if i % 2 == 0 else -1
        closes.append(D(base))
    r = rsi(closes, 14)
    assert r is not None
    assert Decimal("20") < r < Decimal("80")


def test_macd_none_when_insufficient():
    assert macd([D(i) for i in range(10)]) is None


def test_macd_positive_on_uptrend():
    closes = [D(100 + i) for i in range(60)]
    line, signal, hist = macd(closes)
    assert line > 0  # fast EMA above slow EMA in an uptrend


def test_atr_positive_with_range():
    highs = [D(101 + i) for i in range(30)]
    lows = [D(99 + i) for i in range(30)]
    closes = [D(100 + i) for i in range(30)]
    a = atr(highs, lows, closes, 14)
    assert a is not None and a > 0


def test_atr_none_when_insufficient():
    assert atr([D(1)], [D(1)], [D(1)], 14) is None


def test_volume_ratio_detects_spike():
    vols = [D(100)] * 20 + [D(300)]
    r = volume_ratio(vols, 20)
    assert r == Decimal("3")
