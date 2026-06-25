"""End-to-end paper demo - NO LLM, NO network.

Replays a deterministic synthetic (trending) market through the full pipeline:
features -> dummy strategy -> Risk Manager -> Paper Broker -> SQLite recorder.
Run it to see the whole machine work and to produce a paper.sqlite you can query.

    python scripts/run_paper_demo.py
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from bot.config.risk_config import load_risk_config
from bot.execution.paper import PaperBroker, PaperConfig
from bot.marketdata.synthetic import SyntheticCandleSource
from bot.orchestrator.tick import run_tick
from bot.persistence.recorder import Recorder
from bot.risk.manager import RiskManager
from bot.strategy.dummy import DummyStrategy

SYMBOL = "BTC"
WARMUP = 60  # need enough bars for EMA50 / RSI14 / ATR14


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    cfg = load_risk_config(root / "bot/config/default_risk.yaml")

    source = SyntheticCandleSource(
        seed=7, base_price=Decimal("100000"), n=300,
        drift_bps_per_bar=Decimal("3"), vol_bps=Decimal("40"), spread_bps=Decimal("1"),
    )
    series = source.fetch_candles(SYMBOL, "5m", 300)
    meta = source.latest_meta(SYMBOL)

    broker = PaperBroker(PaperConfig(starting_balance_usdc=Decimal("1000")))
    risk = RiskManager(cfg)
    strategy = DummyStrategy()
    import os
    db_path = os.environ.get("DEMO_DB", str(root / "data/paper_demo.sqlite"))
    recorder = Recorder(db_path)

    last_day = None
    fills = 0
    for i in range(WARMUP, len(series)):
        window = series[:i + 1]
        now = window[-1].open_time
        if last_day is not None and now.date() != last_day:
            broker.new_day(window[-1].close)
        last_day = now.date()

        result = run_tick(window, meta, SYMBOL, strategy, risk, broker, now, recorder)
        if result.execution.filled:
            fills += 1

    final_price = series[-1].close
    final_equity = broker.equity(final_price)
    print("=== paper demo complete ===")
    print(f"ticks run        : {len(series) - WARMUP}")
    print(f"fills            : {fills}")
    print("start equity     : 1000")
    print(f"final equity     : {final_equity:.2f}")
    print(f"net PnL          : {final_equity - Decimal('1000'):.2f}")
    print(f"open position    : {broker.position}")
    print(f"db counts        : {recorder.counts()}")
    print(f"db file          : {db_path}")
    recorder.close()


if __name__ == "__main__":
    main()
