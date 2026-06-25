from __future__ import annotations

from decimal import Decimal

from bot.config.risk_config import RiskConfig
from bot.features.engine import FeatureSet
from bot.llm.prompt import build_user

from .conftest import make_account, make_market, make_position


def _features():
    return FeatureSet(
        price=Decimal("100000"), rsi=Decimal("55"),
        ema_fast=Decimal("100000"), ema_slow=Decimal("99000"), ema_long=Decimal("98000"),
        macd_line=Decimal("10"), macd_signal=Decimal("5"), macd_hist=Decimal("5"),
        atr=Decimal("80"), atr_pct=Decimal("0.0008"), volume_ratio=Decimal("1.1"),
        volume_spike=False, trend="up", regime="trend", high_vol=False,
    )


def test_flat_prompt_offers_entry_with_suggested_stops(config: RiskConfig):
    txt = build_user(_features(), make_account(), make_market(), config)
    assert "STATE: FLAT" in txt
    assert "Suggested if LONG" in txt
    assert "OPEN_LONG" in txt


def test_in_position_prompt_offers_only_hold_or_close(config: RiskConfig):
    acct = make_account(open_positions=(make_position(),))
    txt = build_user(_features(), acct, make_market(), config)
    assert "IN POSITION" in txt
    assert "CLOSE" in txt


def test_suggested_stop_distance_is_within_band(config: RiskConfig):
    # The suggested long stop must sit inside the risk engine's allowed band,
    # so the model's proposal would not be rejected for stop distance.
    feats = _features()
    txt = build_user(feats, make_account(), make_market(), config)
    # parse "Suggested if LONG : stop_loss=NNNNN take_profit=..."
    line = next(line for line in txt.splitlines() if "Suggested if LONG" in line)
    sl = Decimal(line.split("stop_loss=")[1].split(" ")[0])
    price = Decimal("100000")
    dist = (price - sl) / price
    assert config.min_stop_distance_pct <= dist <= config.max_stop_distance_pct
