from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from bot.analytics import dashboard, report
from bot.common.types import Action, PositionIntent, Side
from bot.contracts.decision import Decision, hold_decision
from bot.contracts.execution import ExecutionResult
from bot.contracts.verdict import RiskVerdict
from bot.features.engine import FeatureSet
from bot.persistence.recorder import Recorder

NOW = datetime(2026, 6, 20, 12, 0, 0)


def _features():
    return FeatureSet(
        price=Decimal("100000"), rsi=Decimal("55"), ema_fast=None, ema_slow=None,
        ema_long=None, macd_line=None, macd_signal=None, macd_hist=None, atr=Decimal("500"),
        atr_pct=Decimal("0.005"), volume_ratio=None, volume_spike=False,
        trend="up", regime="trend", high_vol=False,
    )


def _account():
    from bot.contracts.market import AccountState
    return AccountState(
        equity_usdc=Decimal("1000"), balance_usdc=Decimal("1000"),
        available_margin_usdc=Decimal("1000"), day_start_equity_usdc=Decimal("1000"),
        high_water_mark_usdc=Decimal("1000"),
    )


def _open_decision():
    return Decision(
        schema_version="1.0", action=Action.BUY, symbol="BTC", confidence=Decimal("0.8"),
        position_intent=PositionIntent.OPEN_LONG, notional_usdc=Decimal("100"),
        risk_usdc=Decimal("5"), leverage=2, stop_loss=Decimal("99000"),
        reasoning_summary="open",
    )


def _close_decision():
    return Decision(
        schema_version="1.0", action=Action.SELL, symbol="BTC", confidence=Decimal("0.7"),
        position_intent=PositionIntent.CLOSE, reasoning_summary="close",
    )


def _verdict(dec):
    return RiskVerdict(approved=True, evaluated_at=NOW, risk_config_version="t",
                       adjusted_decision=dec)


def _exec(intent, fee, realized, filled=True):
    return ExecutionResult(
        filled=filled, action=Action.BUY, order_id="x", side=Side.LONG,
        fill_price=Decimal("100000"), size=Decimal("0.001"), notional_usdc=Decimal("100"),
        fee_usdc=Decimal(fee), realized_pnl_usdc=Decimal(realized), detail=intent, executed_at=NOW,
    )


def test_report_metrics(tmp_path):
    rec = Recorder(tmp_path / "a.sqlite")
    # one open (fee 0.05), a winning close (+5), a losing close (-3)
    rec.record_tick(NOW, "BTC", _features(), _open_decision(), _verdict(_open_decision()),
                    _exec("OPEN_LONG", "0.05", "0"), _account())
    rec.record_tick(NOW, "BTC", _features(), _close_decision(), _verdict(_close_decision()),
                    _exec("CLOSE", "0.05", "5"), _account())
    rec.record_tick(NOW, "BTC", _features(), _close_decision(), _verdict(_close_decision()),
                    _exec("CLOSE", "0.05", "-3"), _account())
    # a HOLD tick (no fill) - counts as a prompt, not a trade
    rec.record_tick(NOW, "BTC", _features(), hold_decision("BTC", "x"),
                    RiskVerdict(approved=True, evaluated_at=NOW, risk_config_version="t",
                                adjusted_decision=hold_decision("BTC", "x")),
                    ExecutionResult(filled=False, action=Action.HOLD), _account())
    path = rec.path
    rec.close()

    rep = report.compute(path)
    assert rep.total_trades == 2
    assert rep.wins == 1 and rep.losses == 1
    assert abs(rep.win_rate - 50.0) < 1e-9
    # net = -0.05 (open fee) + 5 + (-3) = 1.95
    assert abs(rep.net_realized_pnl - 1.95) < 1e-9
    assert rep.prompts_processed == 4
    assert rep.profit_factor is not None and abs(rep.profit_factor - (5 / 3)) < 1e-9


def test_dashboard_renders(tmp_path):
    rec = Recorder(tmp_path / "b.sqlite")
    rec.record_tick(NOW, "BTC", _features(), _close_decision(), _verdict(_close_decision()),
                    _exec("CLOSE", "0.05", "5"), _account())
    path = rec.path
    rec.close()

    rep = report.compute(path)
    out = tmp_path / "dash.html"
    dashboard.render(rep, out, account="test")
    html = out.read_text(encoding="utf-8")
    assert "Cumulative PnL" in html
    assert "Performance by Symbol" in html
    assert "BTC" in html
