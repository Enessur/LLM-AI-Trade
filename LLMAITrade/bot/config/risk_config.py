"""RiskConfig — all risk limits live here, never hardcoded in logic.

Every limit is versioned. The version is stamped onto every verdict so you can
always answer "which rules governed this trade?". Loaded from YAML; validated
strictly so a typo in the config can't silently disable a guardrail.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from bot.common.money import ZERO, to_decimal


class RiskConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str

    # --- position / size caps ---
    max_leverage: int
    max_notional_usdc: Decimal
    max_position_size: Decimal
    max_open_positions: int

    # --- loss / risk budget ---
    max_risk_per_trade_pct: Decimal      # fraction of equity, e.g. 0.01 = 1%
    max_risk_per_trade_usdc: Decimal     # absolute cap on per-trade risk
    max_daily_loss_usdc: Decimal         # absolute daily loss halt
    max_daily_loss_pct: Decimal          # daily loss halt as fraction of day-start equity
    max_total_drawdown_pct: Decimal      # halt vs high-water mark
    daily_risk_budget_usdc: Decimal      # total risk allowed to deploy per day

    # --- frequency / behavior ---
    max_trades_per_day: int
    cooldown_seconds: int                # min gap after any trade
    post_loss_cooldown_seconds: int      # extra gap after a losing close (anti-revenge)
    min_confidence: Decimal              # reject proposals below this

    # --- market-condition filters ---
    max_atr_pct: Decimal                 # block opens when ATR/price exceeds this
    max_spread_bps: Decimal              # block opens when spread too wide
    max_abs_funding_rate: Decimal        # block opens when |funding| too extreme

    # --- mandatory protection ---
    require_stop_loss: bool
    require_take_profit: bool
    min_stop_distance_pct: Decimal       # SL too close → instant stop
    max_stop_distance_pct: Decimal       # SL too far → excessive risk per unit

    # --- behavior switches ---
    clamp_instead_of_reject: bool        # True: cap leverage/notional; False: reject
    min_order_notional_usdc: Decimal     # below this, the trade is pointless → reject
    allow_add: bool = False              # False: no pyramiding (reject ADD intents)

    @field_validator(
        "max_notional_usdc", "max_position_size", "max_risk_per_trade_pct",
        "max_risk_per_trade_usdc", "max_daily_loss_usdc", "max_daily_loss_pct",
        "max_total_drawdown_pct", "daily_risk_budget_usdc", "min_confidence",
        "max_atr_pct", "max_spread_bps", "max_abs_funding_rate",
        "min_stop_distance_pct", "max_stop_distance_pct", "min_order_notional_usdc",
        mode="before",
    )
    @classmethod
    def _coerce_decimal(cls, v: object) -> Decimal:
        # Accept ints/strings from YAML; reject floats to keep Decimal discipline.
        return to_decimal(v) if not isinstance(v, Decimal) else v

    @field_validator(
        "max_notional_usdc", "max_position_size", "max_risk_per_trade_pct",
        "max_risk_per_trade_usdc", "max_daily_loss_usdc", "daily_risk_budget_usdc",
        "min_order_notional_usdc",
    )
    @classmethod
    def _must_be_positive(cls, v: Decimal) -> Decimal:
        if v <= ZERO:
            raise ValueError("must be > 0")
        return v

    @field_validator("max_leverage", "max_open_positions", "max_trades_per_day")
    @classmethod
    def _int_positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("must be >= 1")
        return v


def load_risk_config(path: str | Path) -> RiskConfig:
    """Load + strictly validate a risk config from YAML. Numbers are read as
    Decimal so no float precision creeps into limits."""
    text = Path(path).read_text(encoding="utf-8")
    # yaml parses 0.01 as float; round-trip through str so to_decimal accepts it.
    raw = yaml.safe_load(text) or {}
    coerced = {k: (str(v) if isinstance(v, float) else v) for k, v in raw.items()}
    return RiskConfig.model_validate(coerced)
