"""End-to-end smoke test of the full LLM-free pipeline over a synthetic market."""

from __future__ import annotations

from decimal import Decimal

from bot.config.risk_config import RiskConfig
from bot.execution.paper import PaperBroker, PaperConfig
from bot.marketdata.synthetic import SyntheticCandleSource
from bot.orchestrator.tick import run_tick
from bot.risk.manager import RiskManager
from bot.strategy.dummy import DummyStrategy

# `config` fixture is provided automatically by tests/conftest.py

WARMUP = 60


def _series(drift="3"):
    src = SyntheticCandleSource(
        seed=7, base_price=Decimal("100000"), n=200,
        drift_bps_per_bar=Decimal(drift), vol_bps=Decimal("40"), spread_bps=Decimal("1"),
    )
    return src.fetch_candles("BTC", "5m", 200), src.latest_meta("BTC")


def test_pipeline_runs_and_opens_a_position(config: RiskConfig):
    series, meta = _series(drift="3")  # uptrend
    broker = PaperBroker(PaperConfig(starting_balance_usdc=Decimal("1000")))
    risk = RiskManager(config)
    strat = DummyStrategy()

    opened = False
    for i in range(WARMUP, len(series)):
        window = series[: i + 1]
        res = run_tick(window, meta, "BTC", strat, risk, broker, window[-1].open_time)
        if res.execution.filled and res.execution.action.value == "BUY":
            opened = True
            break
    assert opened, "uptrend should eventually trigger a long entry"


def test_pipeline_never_executes_without_risk_approval(config: RiskConfig):
    # Force every proposal to be rejected via an impossible min_confidence,
    # then assert nothing ever fills.
    strict = config.model_copy(update={"min_confidence": Decimal("0.999")})
    series, meta = _series(drift="3")
    broker = PaperBroker(PaperConfig(starting_balance_usdc=Decimal("1000")))
    risk = RiskManager(strict)
    strat = DummyStrategy()

    for i in range(WARMUP, len(series)):
        window = series[: i + 1]
        res = run_tick(window, meta, "BTC", strat, risk, broker, window[-1].open_time)
        assert not res.execution.filled
    assert broker.position is None


def test_pipeline_records_to_db(config: RiskConfig, tmp_path):
    from bot.persistence.recorder import Recorder

    series, meta = _series(drift="3")
    broker = PaperBroker()
    risk = RiskManager(config)
    strat = DummyStrategy()
    rec = Recorder(tmp_path / "t.sqlite")

    n = 0
    for i in range(WARMUP, WARMUP + 20):
        window = series[: i + 1]
        run_tick(window, meta, "BTC", strat, risk, broker, window[-1].open_time, recorder=rec)
        n += 1
    counts = rec.counts()
    rec.close()
    assert counts["ticks"] == n
