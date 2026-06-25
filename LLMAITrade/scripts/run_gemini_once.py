"""ONE real decision cycle on LIVE Hyperliquid BTC data, using the real Gemini
model, executed on PAPER (no real money, no orders sent anywhere).

  live candles (Hyperliquid Info, read-only)
    -> features -> Gemini proposal -> Risk Manager -> Paper Broker -> printout

Requires GEMINI_API_KEY in the environment. Makes exactly ONE LLM call.
Run:  python scripts/run_gemini_once.py
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from bot.config.risk_config import load_risk_config
from bot.execution.paper import PaperBroker, PaperConfig
from bot.llm.config import LlmConfig
from bot.llm.provider.gemini import GeminiProvider
from bot.llm.strategy import LlmStrategy
from bot.marketdata.hyperliquid import HyperliquidCandleSource
from bot.orchestrator.tick import run_tick
from bot.risk.manager import RiskManager

SYMBOL = "BTC"


def main() -> None:
    if not os.environ.get("GEMINI_API_KEY"):
        print('GEMINI_API_KEY not set. Run:  $env:GEMINI_API_KEY = "your-key"')
        return

    root = Path(__file__).resolve().parent.parent
    risk_cfg = load_risk_config(root / "bot/config/default_risk.yaml")
    llm_cfg = LlmConfig()

    print("fetching live Hyperliquid candles (read-only)...")
    source = HyperliquidCandleSource(testnet=False)
    try:
        candles = source.fetch_candles(SYMBOL, "5m", 300)
        meta = source.latest_meta(SYMBOL)
    except Exception as e:  # noqa: BLE001
        print(f"could not fetch candles: {type(e).__name__}: {e}")
        return
    if not candles:
        print("no candles returned.")
        return
    print(f"got {len(candles)} candles, last close = {candles[-1].close}")

    broker = PaperBroker(PaperConfig(starting_balance_usdc=Decimal("1000")))
    risk = RiskManager(risk_cfg)
    strategy = LlmStrategy(GeminiProvider(llm_cfg), llm_cfg, risk_cfg)

    now = datetime.now(tz=timezone.utc)
    print("asking Gemini for one decision...")
    res = run_tick(candles, meta, SYMBOL, strategy, risk, broker, now)

    d, v, ex = res.decision, res.verdict, res.execution
    print("\n--- RAW MODEL OUTPUT ---")
    print(strategy.last_raw_text)
    print("\n--- DECISION (proposal) ---")
    print(f"action={d.action.value} intent={d.position_intent.value} "
          f"confidence={d.confidence} leverage={d.leverage}")
    print(f"notional={d.notional_usdc} sl={d.stop_loss} tp={d.take_profit}")
    print(f"reasoning: {d.reasoning_summary}")
    print("\n--- RISK VERDICT ---")
    print(f"approved={v.approved} reject_reason={v.reject_reason.value} detail={v.reject_detail}")
    if v.applied_caps:
        print("caps:", [f"{c.field} {c.requested}->{c.capped_to}" for c in v.applied_caps])
    if v.adjusted_decision:
        a = v.adjusted_decision
        print(f"adjusted: notional={a.notional_usdc} leverage={a.leverage} risk={a.risk_usdc}")
    print("\n--- EXECUTION (paper) ---")
    print(f"filled={ex.filled} side={ex.side} fill_price={ex.fill_price} "
          f"size={ex.size} fee={ex.fee_usdc} detail={ex.detail}")
    print(f"\nfeatures: trend={res.features.trend} regime={res.features.regime} "
          f"rsi={res.features.rsi} atr_pct={res.features.atr_pct}")


if __name__ == "__main__":
    main()
