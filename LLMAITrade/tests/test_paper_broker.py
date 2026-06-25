from datetime import datetime
from decimal import Decimal

from bot.common.types import Action, PositionIntent, Side
from bot.contracts.decision import Decision
from bot.contracts.market import MarketContext
from bot.execution.paper import PaperBroker, PaperConfig

NOW = datetime(2026, 6, 20, 12, 0, 0)


def D(v):
    return Decimal(str(v))


def market(price="100000"):
    return MarketContext(symbol="BTC", timestamp=NOW, mid_price=D(price), atr=D("500"))


def open_long(notional="200", sl="99000", tp="102000"):
    return Decision(
        schema_version="1.0", action=Action.BUY, symbol="BTC", confidence=D("0.8"),
        position_intent=PositionIntent.OPEN_LONG, notional_usdc=D(notional),
        risk_usdc=D("2"), leverage=2, stop_loss=D(sl), take_profit=D(tp),
        reasoning_summary="t",
    )


def test_open_long_creates_position_and_charges_fee():
    b = PaperBroker(PaperConfig(starting_balance_usdc=D("1000")))
    res = b.execute(open_long(), market(), NOW)
    assert res.filled
    assert b.position is not None
    assert b.position.side == Side.LONG
    # fee deducted from cash balance
    assert b.balance_usdc < D("1000")
    # buy fills at or above mid due to slippage
    assert res.fill_price >= D("100000")


def test_cannot_open_second_position():
    b = PaperBroker()
    b.execute(open_long(), market(), NOW)
    res = b.execute(open_long(), market(), NOW)
    assert not res.filled


def test_close_realizes_pnl():
    b = PaperBroker(PaperConfig(starting_balance_usdc=D("1000")))
    b.execute(open_long(), market("100000"), NOW)
    close = Decision(
        schema_version="1.0", action=Action.SELL, symbol="BTC", confidence=D("0.7"),
        position_intent=PositionIntent.CLOSE, reasoning_summary="t",
    )
    res = b.execute(close, market("101000"), NOW)  # price up 1%
    assert res.filled
    assert b.position is None
    assert res.realized_pnl_usdc > 0  # profitable close


def test_protective_stop_loss_triggers():
    b = PaperBroker(PaperConfig(starting_balance_usdc=D("1000")))
    b.execute(open_long(sl="99000"), market("100000"), NOW)
    # price drops through the stop
    res = b.process_protective_orders(D("98900"), NOW)
    assert res is not None and res.filled
    assert res.detail.endswith("stop_loss")
    assert b.position is None


def test_protective_take_profit_triggers():
    b = PaperBroker(PaperConfig(starting_balance_usdc=D("1000")))
    b.execute(open_long(tp="102000"), market("100000"), NOW)
    res = b.process_protective_orders(D("102500"), NOW)
    assert res is not None and res.filled
    assert res.detail.endswith("take_profit")
    assert res.realized_pnl_usdc > 0


def test_no_protective_order_when_flat():
    b = PaperBroker()
    assert b.process_protective_orders(D("100000"), NOW) is None


def test_equity_reflects_unrealized():
    b = PaperBroker(PaperConfig(starting_balance_usdc=D("1000")))
    b.execute(open_long(), market("100000"), NOW)
    eq_up = b.equity(D("101000"))
    eq_flat = b.equity(D("100000"))
    assert eq_up > eq_flat
