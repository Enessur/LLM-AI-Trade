"""Shows ONE full trade lifecycle: OPEN -> (price moves) -> CLOSE, with realized
PnL printed at each step. No network, no key, no real money - it drives the real
Risk Manager + Paper Broker so you can see exactly how a position opens and closes.

Run:  python scripts/demo_open_close.py
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from bot.common.types import Action, PositionIntent
from bot.config.risk_config import load_risk_config
from bot.contracts.decision import Decision
from bot.contracts.market import MarketContext
from bot.execution.paper import PaperBroker, PaperConfig
from bot.risk.manager import RiskManager

SYMBOL = "BTC"


def show(label: str, broker: PaperBroker, price: Decimal) -> None:
    pos = broker.position
    pos_s = "FLAT" if pos is None else f"{pos.side.value} size={pos.size} entry={pos.entry_price:.2f}"
    print(f"{label:<22} price={price:>10.2f}  position={pos_s}  "
          f"balance={broker.balance_usdc:.2f}  equity={broker.equity(price):.2f}")


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    cfg = load_risk_config(root / "bot/config/default_risk.yaml")
    risk = RiskManager(cfg)
    broker = PaperBroker(PaperConfig(starting_balance_usdc=Decimal("1000")))
    now = datetime.now(tz=timezone.utc)

    entry_price = Decimal("100000")
    print("=== 1) START (flat) ===")
    show("start", broker, entry_price)

    # --- OPEN a long: model proposes, risk approves/sizes, broker fills ---
    print("\n=== 2) OPEN LONG (model proposes -> risk sizes -> paper fills) ===")
    open_dec = Decision(
        schema_version="1.0", action=Action.BUY, symbol=SYMBOL, confidence=Decimal("0.8"),
        position_intent=PositionIntent.OPEN_LONG, notional_usdc=Decimal("200"),
        risk_usdc=Decimal("10"), leverage=2,
        stop_loss=Decimal("99000"), take_profit=Decimal("101500"),
        reasoning_summary="demo entry",
    )
    market = MarketContext(symbol=SYMBOL, timestamp=now, mid_price=entry_price, atr=Decimal("400"))
    verdict = risk.evaluate(open_dec, broker.snapshot_account(entry_price, now), market, now)
    print(f"risk: approved={verdict.approved} "
          f"sized_notional={verdict.adjusted_decision.notional_usdc} "
          f"risk_usdc={verdict.adjusted_decision.risk_usdc}")
    ex = broker.execute(verdict.adjusted_decision, market, now)
    print(f"fill: side={ex.side.value} fill_price={ex.fill_price:.2f} size={ex.size} fee={ex.fee_usdc}")
    show("after open", broker, entry_price)

    # --- price rises 1.5% -> unrealized profit grows (still OPEN) ---
    print("\n=== 3) PRICE RISES +1.5% (unrealized only, still open) ===")
    up_price = Decimal("101500")
    show("mark-to-market", broker, up_price)

    # --- CLOSE the long: realized PnL is booked ---
    print("\n=== 4) CLOSE (exit -> realized PnL booked) ===")
    now2 = now + timedelta(minutes=30)
    close_dec = Decision(
        schema_version="1.0", action=Action.SELL, symbol=SYMBOL, confidence=Decimal("0.7"),
        position_intent=PositionIntent.CLOSE, reasoning_summary="demo exit",
    )
    market2 = MarketContext(symbol=SYMBOL, timestamp=now2, mid_price=up_price, atr=Decimal("400"))
    v2 = risk.evaluate(close_dec, broker.snapshot_account(up_price, now2), market2, now2)
    ex2 = broker.execute(v2.adjusted_decision, market2, now2)
    print(f"close fill: price={ex2.fill_price:.2f} size={ex2.size} fee={ex2.fee_usdc} "
          f"REALIZED_PNL={ex2.realized_pnl_usdc}")
    show("after close", broker, up_price)

    print("\n=== SUMMARY ===")
    print(f"net realized PnL: {broker.balance_usdc - Decimal('1000'):.2f} USDC "
          f"(this is booked profit, not unrealized)")
    print("Note: in the live bot this CLOSE happens either when the LLM proposes CLOSE, "
          "or automatically when price hits the stop-loss / take-profit.")


if __name__ == "__main__":
    main()
