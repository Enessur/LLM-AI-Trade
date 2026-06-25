"""Live paper-trading loop with auto-updating HTML dashboard.

Every `interval` seconds: fetch live Hyperliquid candles -> Gemini proposal ->
Risk Manager -> Paper Broker -> SQLite log -> rewrite dashboard. NO real money,
NO orders sent to any exchange. Ctrl+C stops cleanly.

Requires GEMINI_API_KEY. Open the dashboard HTML in a browser; it auto-refreshes.

Examples:
    python scripts/run_live_paper.py
    python scripts/run_live_paper.py --interval 300 --symbol BTC
    python scripts/run_live_paper.py --interval 5 --max-ticks 3   (quick smoke)
"""

from __future__ import annotations

import argparse
import os
from decimal import Decimal
from pathlib import Path

from bot.config.risk_config import load_risk_config
from bot.execution.paper import PaperBroker, PaperConfig
from bot.llm.config import LlmConfig
from bot.llm.provider.gemini import GeminiProvider
from bot.llm.strategy import LlmStrategy
from bot.marketdata.hyperliquid import HyperliquidCandleSource
from bot.orchestrator.runner import LiveRunner
from bot.persistence.recorder import Recorder
from bot.risk.manager import RiskManager


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--symbol", default="BTC")
    p.add_argument("--interval", type=int, default=300, help="loop seconds (default 300 = 5 min)")
    p.add_argument("--limit", type=int, default=300, help="candles per fetch")
    p.add_argument("--balance", default="1000", help="starting paper balance USDC")
    p.add_argument("--db", default=None)
    p.add_argument("--dashboard", default=None)
    p.add_argument("--max-ticks", type=int, default=None)
    p.add_argument("--testnet", action="store_true", help="use Hyperliquid testnet data")
    args = p.parse_args()

    if not os.environ.get("GEMINI_API_KEY"):
        print('GEMINI_API_KEY not set. Run:  $env:GEMINI_API_KEY = "your-key"')
        return

    root = Path(__file__).resolve().parent.parent
    db = args.db or str(root / "data/live_paper.sqlite")
    dash = args.dashboard or str(root / "data/dashboard.html")

    risk_cfg = load_risk_config(root / "bot/config/default_risk.yaml")
    llm_cfg = LlmConfig()

    source = HyperliquidCandleSource(testnet=args.testnet)
    strategy = LlmStrategy(GeminiProvider(llm_cfg), llm_cfg, risk_cfg)
    risk = RiskManager(risk_cfg)
    broker = PaperBroker(PaperConfig(starting_balance_usdc=Decimal(args.balance)))
    recorder = Recorder(db)

    runner = LiveRunner(
        source=source, symbol=args.symbol, interval="5m",
        candle_limit=args.limit, strategy=strategy, risk=risk, broker=broker,
        recorder=recorder, dashboard_path=dash, loop_seconds=args.interval,
        account_label=f"paper-{args.symbol.lower()}",
    )
    print(f"Open this in your browser to watch live:\n  {dash}")
    runner.run(max_ticks=args.max_ticks)


if __name__ == "__main__":
    main()
