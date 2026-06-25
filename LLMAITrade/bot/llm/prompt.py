"""Prompt builder. Deterministic: same inputs -> same prompts.

Style: MEAN-REVERSION. The bot fades extremes - buys when price is oversold /
stretched below its mean, shorts when overbought / stretched above - and targets
a move back toward the moving average (a modest target), not a long trend ride.
This matches how the model naturally reasons, so instructions and behavior agree.

The system prompt sets STYLE only. It is position-aware (flat -> open/hold;
in-position -> hold/close, no pyramiding). The user prompt hands the model
concrete, in-band stop/target levels so proposals are not rejected.
"""

from __future__ import annotations

from decimal import Decimal

from bot.config.risk_config import RiskConfig
from bot.contracts.market import AccountState, MarketContext
from bot.features.engine import FeatureSet
from bot.llm.config import LlmConfig

ZERO = Decimal("0")
TWO = Decimal("2")
TP_MULT = Decimal("1.5")  # mean-reversion: modest target (1.5x the stop distance)


def build_system(cfg: LlmConfig) -> str:
    return (
        f"You are a {cfg.persona}. You PROPOSE one trading decision for a single "
        "symbol. You do not execute trades and you do not set risk limits: a "
        "deterministic risk engine validates, resizes, or rejects your proposal. "
        "If you are not confident, propose HOLD.\n\n"
        "STRATEGY (mean-reversion):\n"
        "- Go LONG when price is OVERSOLD / stretched BELOW its mean (e.g. low RSI, "
        "price well under EMA) and a bounce back toward the mean looks likely.\n"
        "- Go SHORT when price is OVERBOUGHT / stretched ABOVE its mean (high RSI, "
        "price well over EMA) and a pullback looks likely.\n"
        "- Your target is reversion toward the moving average - a MODEST move, not a "
        "long trend ride. Do not chase momentum; fade the extreme.\n"
        "- If price is near its mean (no extreme), propose HOLD.\n\n"
        "Position rules:\n"
        "- If FLAT: propose OPEN_LONG, OPEN_SHORT, or HOLD.\n"
        "- If a position is OPEN: propose only HOLD (keep) or CLOSE (exit). "
        "Do NOT open a new position or ADD.\n\n"
        "Respond with ONLY a single JSON object, no prose, no markdown, matching "
        "exactly this schema (no extra fields):\n"
        '{\n'
        '  "schema_version": "1.0",\n'
        '  "action": "BUY" | "SELL" | "HOLD",\n'
        '  "symbol": string,\n'
        '  "confidence": number in [0,1],\n'
        '  "position_intent": "OPEN_LONG"|"OPEN_SHORT"|"CLOSE"|"NONE",\n'
        '  "notional_usdc": number >= 0,\n'
        '  "risk_usdc": number >= 0,\n'
        '  "leverage": integer >= 1,\n'
        '  "stop_loss": number > 0 or null,\n'
        '  "take_profit": number > 0 or null,\n'
        '  "time_in_force": "GTC" | "IOC",\n'
        '  "reasoning_summary": short string\n'
        '}\n'
        "HOLD must pair with position_intent NONE. To CLOSE, use action SELL for a "
        "long or BUY for a short, with position_intent CLOSE. For a new entry you "
        "MUST include a stop_loss; use the suggested levels provided in the data."
    )


def _fmt(v: Decimal | None, places: str = "0.01") -> str:
    if v is None:
        return "n/a"
    return str(v.quantize(Decimal(places)))


def build_user(
    features: FeatureSet,
    account: AccountState,
    market: MarketContext,
    risk: RiskConfig,
) -> str:
    price = market.mid_price
    pos = account.position_for(market.symbol)

    # Suggested in-band stop distance from ATR (2x ATR), clamped inside the risk
    # engine's [min, max] band. Mean-reversion target is modest: TP_MULT x stop.
    atr_pct = features.atr_pct if features.atr_pct else Decimal("0.005")
    lo = risk.min_stop_distance_pct + Decimal("0.0005")
    hi = risk.max_stop_distance_pct - Decimal("0.005")
    dist = max(lo, min(TWO * atr_pct, hi))
    long_sl = (price * (Decimal("1") - dist)).quantize(Decimal("0.01"))
    long_tp = (price * (Decimal("1") + TP_MULT * dist)).quantize(Decimal("0.01"))
    short_sl = (price * (Decimal("1") + dist)).quantize(Decimal("0.01"))
    short_tp = (price * (Decimal("1") - TP_MULT * dist)).quantize(Decimal("0.01"))

    if pos is not None:
        state = (
            f"STATE: IN POSITION -> {pos.side.value} size={pos.size} "
            f"entry={_fmt(pos.entry_price)} sl={_fmt(pos.stop_loss)} tp={_fmt(pos.take_profit)}\n"
            "Decide HOLD (keep) or CLOSE (exit). Close if price has reverted to the "
            "mean or the thesis is invalidated. Do not open or add."
        )
    else:
        state = (
            "STATE: FLAT. Decide OPEN_LONG (if oversold), OPEN_SHORT (if overbought), or HOLD.\n"
            f"Suggested if LONG : stop_loss={long_sl} take_profit={long_tp}\n"
            f"Suggested if SHORT: stop_loss={short_sl} take_profit={short_tp}\n"
            f"(stop ~{(dist * Decimal('100')).quantize(Decimal('0.01'))}% from price; "
            "target is a modest reversion toward the mean - use these or close values)"
        )

    atr_disp = f"{(features.atr_pct * Decimal('100')).quantize(Decimal('0.01'))}%" if features.atr_pct else "n/a"
    return (
        f"SYMBOL: {market.symbol}\n"
        f"MARKET: price={_fmt(price)} spread_bps={market.spread_bps} funding={market.funding_rate}\n"
        f"INDICATORS: rsi14={_fmt(features.rsi)} ema_fast={_fmt(features.ema_fast)} "
        f"ema_slow={_fmt(features.ema_slow)} ema_long={_fmt(features.ema_long)} "
        f"macd_hist={_fmt(features.macd_hist, '0.0001')} atr_pct={atr_disp} "
        f"trend={features.trend} regime={features.regime} high_vol={features.high_vol}\n"
        f"ACCOUNT: equity={_fmt(account.equity_usdc)} avail_margin={_fmt(account.available_margin_usdc)} "
        f"trades_today={account.trades_today}\n"
        f"{state}\n"
        f"CONSTRAINTS (risk engine enforces regardless): max_leverage={risk.max_leverage} "
        f"max_notional_usdc={risk.max_notional_usdc} min_confidence={risk.min_confidence}\n"
        f"Propose one decision now as JSON."
    )
