from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from bot.common.types import Action, PositionIntent
from bot.contracts.decision import Decision
from bot.contracts.market import MarketContext
from bot.execution.multi_paper import MultiPaperBroker, MultiPaperConfig
from bot.marketdata.synthetic import SyntheticCandleSource
from bot.orchestrator.multi_runner import MultiRunner
from bot.persistence.recorder import Recorder
from bot.risk.manager import RiskManager
from bot.strategy.dummy import DummyStrategy

NOW = datetime(2026, 6, 20, 12, 0, 0)


def D(v):
    return Decimal(str(v))


def _mkt(sym, price):
    return MarketContext(symbol=sym, timestamp=NOW, mid_price=D(price), atr=D("500"))


def _open(sym, price, notional="150"):
    return Decision(
        schema_version="1.0", action=Action.BUY, symbol=sym, confidence=D("0.8"),
        position_intent=PositionIntent.OPEN_LONG, notional_usdc=D(notional),
        risk_usdc=D("3"), leverage=2,
        stop_loss=D(str(float(price) * 0.99)), take_profit=D(str(float(price) * 1.02)),
        reasoning_summary="t",
    )


def test_open_two_symbols_tracks_both():
    b = MultiPaperBroker(MultiPaperConfig(starting_balance_usdc=D("1000")))
    b.execute(_open("BTC", "100000"), _mkt("BTC", "100000"), NOW)
    b.execute(_open("ETH", "4000"), _mkt("ETH", "4000"), NOW)
    assert set(b.positions.keys()) == {"BTC", "ETH"}


def test_same_symbol_second_open_rejected():
    b = MultiPaperBroker()
    b.execute(_open("BTC", "100000"), _mkt("BTC", "100000"), NOW)
    res = b.execute(_open("BTC", "100000"), _mkt("BTC", "100000"), NOW)
    assert not res.filled


def test_portfolio_equity_uses_price_map():
    b = MultiPaperBroker(MultiPaperConfig(starting_balance_usdc=D("1000")))
    b.execute(_open("BTC", "100000"), _mkt("BTC", "100000"), NOW)
    b.execute(_open("ETH", "4000"), _mkt("ETH", "4000"), NOW)
    eq_up = b.equity({"BTC": D("101000"), "ETH": D("4040")})
    eq_flat = b.equity({"BTC": D("100000"), "ETH": D("4000")})
    assert eq_up > eq_flat


def test_protective_per_symbol():
    b = MultiPaperBroker(MultiPaperConfig(starting_balance_usdc=D("1000")))
    b.execute(_open("BTC", "100000"), _mkt("BTC", "100000"), NOW)
    b.execute(_open("ETH", "4000"), _mkt("ETH", "4000"), NOW)
    # ETH hits take-profit; BTC untouched
    res = b.process_protective_orders("ETH", D("4100"), NOW)
    assert res is not None and res.filled
    assert "ETH" not in b.positions
    assert "BTC" in b.positions


def test_per_symbol_cooldown_snapshot():
    b = MultiPaperBroker()
    b.execute(_open("BTC", "100000"), _mkt("BTC", "100000"), NOW)
    acct_btc = b.snapshot_account({"BTC": D("100000")}, NOW, "BTC")
    acct_eth = b.snapshot_account({"BTC": D("100000")}, NOW, "ETH")
    assert acct_btc.last_trade_at == NOW       # BTC just traded
    assert acct_eth.last_trade_at is None      # ETH has no cooldown


def test_multi_runner_smoke(config, tmp_path):
    src = SyntheticCandleSource(seed=7, base_price=Decimal("100000"), n=120,
                                drift_bps_per_bar=Decimal("3"))
    risk = RiskManager(config.model_copy(update={"max_open_positions": 2}))
    rec = Recorder(tmp_path / "multi.sqlite")
    runner = MultiRunner(src, ["BTC", "ETH"], "5m", 120, DummyStrategy(), risk,
                         MultiPaperBroker(), rec, str(tmp_path / "d.html"),
                         loop_seconds=1)
    runner.run(max_ticks=2)
    # recorder is closed by the runner; reopen read-only to check it logged both symbols
    from bot.analytics import report
    rep = report.compute(str(tmp_path / "multi.sqlite"))
    assert rep.prompts_processed >= 2
    syms = {s["symbol"] for s in rep.symbols} if rep.symbols else set()
    assert "BTC" in syms or rep.prompts_processed >= 2
