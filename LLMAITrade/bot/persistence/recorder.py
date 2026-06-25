"""SQLite recorder. Every tick is logged in full: features, the LLM/strategy
proposal, the risk verdict (incl. reject reason and clamps), the execution
result, and an equity snapshot. "An unlogged tick is a tick that never happened."

Decimals are stored as TEXT to preserve exact precision. Datetimes as ISO-8601.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from bot.contracts.decision import Decision
from bot.contracts.execution import ExecutionResult
from bot.contracts.market import AccountState
from bot.contracts.verdict import RiskVerdict
from bot.features.engine import FeatureSet

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ticks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    symbol TEXT NOT NULL,
    price TEXT, rsi TEXT, atr_pct TEXT, trend TEXT, regime TEXT,
    action TEXT, intent TEXT, confidence TEXT,
    approved INTEGER, reject_reason TEXT, reject_detail TEXT,
    config_version TEXT, applied_caps TEXT,
    adj_notional TEXT, adj_leverage INTEGER, adj_risk TEXT,
    filled INTEGER, side TEXT, fill_price TEXT, size TEXT,
    notional TEXT, fee TEXT, realized_pnl TEXT, order_id TEXT,
    equity TEXT, balance TEXT, realized_today TEXT,
    decision_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_ticks_ts ON ticks(ts);
"""


def _s(v: Decimal | None) -> str | None:
    return str(v) if v is not None else None


class Recorder:
    def __init__(self, path: str | Path = "data/paper.sqlite") -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        self.path = str(p)
        self._conn = sqlite3.connect(str(p))
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def record_tick(
        self,
        now: datetime,
        symbol: str,
        features: FeatureSet,
        decision: Decision,
        verdict: RiskVerdict,
        execution: ExecutionResult,
        account: AccountState,
    ) -> int:
        adj = verdict.adjusted_decision
        caps = ";".join(f"{c.field}:{c.requested}->{c.capped_to}" for c in verdict.applied_caps)
        row = (
            now.isoformat(), symbol,
            _s(features.price), _s(features.rsi), _s(features.atr_pct),
            features.trend, features.regime,
            decision.action.value, decision.position_intent.value, _s(decision.confidence),
            1 if verdict.approved else 0, verdict.reject_reason.value, verdict.reject_detail,
            verdict.risk_config_version, caps,
            _s(adj.notional_usdc) if adj else None,
            adj.leverage if adj else None,
            _s(adj.risk_usdc) if adj else None,
            1 if execution.filled else 0,
            execution.side.value if execution.side else None,
            _s(execution.fill_price), _s(execution.size), _s(execution.notional_usdc),
            _s(execution.fee_usdc), _s(execution.realized_pnl_usdc), execution.order_id,
            _s(account.equity_usdc), _s(account.balance_usdc), _s(account.realized_pnl_today_usdc),
            decision.model_dump_json(),
        )
        cur = self._conn.execute(
            """INSERT INTO ticks (
                ts, symbol, price, rsi, atr_pct, trend, regime,
                action, intent, confidence,
                approved, reject_reason, reject_detail, config_version, applied_caps,
                adj_notional, adj_leverage, adj_risk,
                filled, side, fill_price, size, notional, fee, realized_pnl, order_id,
                equity, balance, realized_today, decision_json
            ) VALUES (?,?,?,?,?,?,?, ?,?,?, ?,?,?,?,?, ?,?,?, ?,?,?,?,?,?,?,?, ?,?,?,?)""",
            row,
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def counts(self) -> dict[str, int]:
        cur = self._conn.execute(
            "SELECT COUNT(*), SUM(approved), SUM(filled) FROM ticks"
        )
        total, approved, filled = cur.fetchone()
        return {
            "ticks": total or 0,
            "approved": approved or 0,
            "filled": filled or 0,
        }

    def close(self) -> None:
        self._conn.close()
