"""Live multi-symbol paper loop with auto-updating dashboard.

Trades the top-N coins by Hyperliquid volume (default 3), one position per coin,
all sharing one LLM rate-limit budget so the free tier is respected. NO real
money. Ctrl+C stops cleanly. Requires GEMINI_API_KEY.

Quota math (free tier ~1000 RPD): N symbols x (86400/interval) calls/day.
  3 symbols @ 300s  = ~864/day  (fits)
  5 symbols @ 300s  = ~1440/day (too much - raise interval or lower N)

Examples:
    python scripts/run_live_multi.py --top 3 --interval 300
    python scripts/run_live_multi.py --symbols BTC,ETH,SOL --interval 300
    python scripts/run_live_multi.py --top 3 --interval 5 --max-ticks 2   (smoke)
"""

from __future__ import annotations

import argparse
import os
from decimal import Decimal
from pathlib import Path

from bot.config.risk_config import load_risk_config
from bot.execution.multi_paper import MultiPaperBroker, MultiPaperConfig
from bot.llm.config import LlmConfig
from bot.llm.provider.gemini import GeminiProvider
from bot.llm.strategy import LlmStrategy
from bot.marketdata.hyperliquid import HyperliquidCandleSource
from bot.marketdata.universe import top_symbols_by_volume
from bot.orchestrator.multi_runner import MultiRunner
from bot.persistence.recorder import Recorder
from bot.risk.manager import RiskManager

_FALLBACK = ["BTC", "ETH", "SOL"]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--top", type=int, default=3, help="top N coins by volume")
    p.add_argument("--symbols", default=None, help="manual comma list, e.g. BTC,ETH,SOL")
    p.add_argument("--interval", type=int, default=300)
    p.add_argument("--limit", type=int, default=300)
    p.add_argument("--balance", default="1000")
    p.add_argument("--db", default=None)
    p.add_argument("--dashboard", default=None)
    p.add_argument("--max-ticks", type=int, default=None)
    p.add_argument("--testnet", action="store_true")
    args = p.parse_args()

    if not os.environ.get("GEMINI_API_KEY"):
        print('GEMINI_API_KEY not set. Run:  $env:GEMINI_API_KEY = "your-key"')
        return

    root = Path(__file__).resolve().parent.parent
    db = args.db or str(root / "data/live_multi.sqlite")
    dash = args.dashboard or str(root / "data/dashboard_multi.html")

    # Build the universe.
    if args.symbols:
        universe = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        try:
            universe = top_symbols_by_volume(args.top, testnet=args.testnet)
            print(f"top {args.top} by volume: {universe}")
        except Exception as e:  # noqa: BLE001
            universe = _FALLBACK[: args.top]
            print(f"universe fetch failed ({type(e).__name__}); using fallback {universe}")

    # Quota warning.
    calls_per_day = len(universe) * (86400 // max(args.interval, 1))
    if calls_per_day > 1000:
        print(f"WARNING: ~{calls_per_day} LLM calls/day exceeds the ~1000 free-tier RPD. "
              f"Raise --interval or lower --top. Over-quota symbols will HOLD.")

    risk_cfg = load_risk_config(root / "bot/config/default_risk.yaml")
    # Portfolio limits: allow one position per symbol, scale daily trade cap.
    risk_cfg = risk_cfg.model_copy(update={
        "max_open_positions": len(universe),
        "max_trades_per_day": max(risk_cfg.max_trades_per_day, 10 * len(universe)),
    })
    llm_cfg = LlmConfig()

    source = HyperliquidCandleSource(testnet=args.testnet)
    strategy = LlmStrategy(GeminiProvider(llm_cfg), llm_cfg, risk_cfg)  # one shared rate limiter
    risk = RiskManager(risk_cfg)
    broker = MultiPaperBroker(MultiPaperConfig(starting_balance_usdc=Decimal(args.balance)))
    recorder = Recorder(db)

    runner = MultiRunner(
        source=source, universe=universe, interval="5m", candle_limit=args.limit,
        strategy=strategy, risk=risk, broker=broker, recorder=recorder,
        dashboard_path=dash, loop_seconds=args.interval, account_label="paper-portfolio",
    )
    print(f"Open this in your browser to watch live:\n  {dash}")
    runner.run(max_ticks=args.max_ticks)


if __name__ == "__main__":
    main()
