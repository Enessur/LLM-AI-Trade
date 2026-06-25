"""Analytics over the SQLite tick log.

PnL is computed as an exact cashflow stream so the numbers are "after fees":
  * an OPEN event contributes  -fee
  * a CLOSE event contributes   realized_pnl  (already net of the close fee)
The cumulative sum of these deltas is realized PnL after all fees. Daily PnL is
the same deltas grouped by day. A "trade" is a closing event (win if its delta
is positive, loss if negative).

Returns plain JSON-serializable dicts so the dashboard can embed them directly.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from bot.common.money import ZERO

_OPEN_INTENTS = {"OPEN_LONG", "OPEN_SHORT", "ADD"}
_CLOSE_INTENTS = {"CLOSE", "REDUCE"}


def _d(v: str | None) -> Decimal:
    return Decimal(v) if v not in (None, "") else ZERO


@dataclass
class _SymAgg:
    volume: Decimal = ZERO
    fees: Decimal = ZERO
    pnl: Decimal = ZERO
    wins: int = 0
    losses: int = 0
    trades: int = 0


@dataclass
class Report:
    net_realized_pnl: float = 0.0
    win_rate: float = 0.0
    profit_factor: float | None = None
    avg_win: float = 0.0
    avg_loss: float = 0.0
    total_volume: float = 0.0
    total_fees: float = 0.0
    total_trades: int = 0
    wins: int = 0
    losses: int = 0
    prompts_processed: int = 0
    last_equity: float = 0.0
    cumulative: list[dict] = field(default_factory=list)  # [{"t": iso, "v": float}]
    daily: list[dict] = field(default_factory=list)       # [{"d": "YYYY-MM-DD", "v": float}]
    symbols: list[dict] = field(default_factory=list)


def compute(db_path: str) -> Report:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT ts, symbol, intent, filled, notional, fee, realized_pnl, equity "
            "FROM ticks ORDER BY ts ASC, id ASC"
        ).fetchall()
    finally:
        conn.close()

    rep = Report()
    rep.prompts_processed = len(rows)
    if not rows:
        return rep

    gross_profit = ZERO
    gross_loss = ZERO
    volume = ZERO
    fees = ZERO
    cum = ZERO
    daily: dict[str, Decimal] = defaultdict(lambda: ZERO)
    syms: dict[str, _SymAgg] = defaultdict(_SymAgg)
    last_equity = ZERO

    for ts, symbol, intent, filled, notional, fee, realized, equity in rows:
        last_equity = _d(equity) if equity not in (None, "") else last_equity
        if not filled:
            continue
        n, f, rp = _d(notional), _d(fee), _d(realized)
        volume += n
        fees += f
        sym = syms[symbol]
        sym.volume += n
        sym.fees += f

        day = ts[:10]
        if intent in _OPEN_INTENTS:
            delta = -f
        elif intent in _CLOSE_INTENTS:
            delta = rp
            rep.total_trades += 1
            sym.trades += 1
            if rp > ZERO:
                gross_profit += rp
                rep.wins += 1
                sym.wins += 1
            elif rp < ZERO:
                gross_loss += -rp
                rep.losses += 1
                sym.losses += 1
        else:
            delta = ZERO

        cum += delta
        daily[day] += delta
        sym.pnl += delta
        rep.cumulative.append({"t": ts, "v": float(cum)})

    rep.daily = [{"d": d, "v": float(v)} for d, v in sorted(daily.items())]
    rep.net_realized_pnl = float(cum)
    rep.total_volume = float(volume)
    rep.total_fees = float(fees)
    rep.last_equity = float(last_equity)
    rep.wins = rep.wins
    decided = rep.wins + rep.losses
    rep.win_rate = (rep.wins / decided * 100.0) if decided else 0.0
    rep.profit_factor = float(gross_profit / gross_loss) if gross_loss > ZERO else None
    rep.avg_win = float(gross_profit / rep.wins) if rep.wins else 0.0
    rep.avg_loss = float(-gross_loss / rep.losses) if rep.losses else 0.0

    rep.symbols = [
        {
            "symbol": s,
            "win_rate": (a.wins / (a.wins + a.losses) * 100.0) if (a.wins + a.losses) else 0.0,
            "pnl": float(a.pnl), "fees": float(a.fees), "volume": float(a.volume),
            "wins": a.wins, "losses": a.losses, "trades": a.trades,
        }
        for s, a in sorted(syms.items())
    ]
    return rep
