"""MultiRunner - live loop across several symbols (a small portfolio).

Each tick, for every symbol in the universe:
  fetch candles -> features -> protective SL/TP -> account snapshot ->
  strategy proposal -> Risk Manager -> (if approved) execute -> record.

One shared LlmStrategy (and therefore one shared rate limiter) is used across all
symbols, so the TOTAL number of LLM calls per day stays inside the free-tier
quota; when the budget is exhausted, remaining symbols simply get HOLD.

Clean shutdown on Ctrl+C: the current tick finishes, the final dashboard is
written, the recorder is closed, and a summary is printed.
"""

from __future__ import annotations

import contextlib
import signal
import time
from datetime import datetime, timezone
from decimal import Decimal

from bot.analytics import dashboard, report
from bot.common.money import ZERO
from bot.common.types import PositionIntent
from bot.contracts.decision import Decision
from bot.contracts.market import MarketContext
from bot.contracts.verdict import RiskVerdict
from bot.execution.multi_paper import MultiPaperBroker
from bot.features.engine import build_features
from bot.marketdata.base import CandleSource
from bot.persistence.recorder import Recorder
from bot.risk.manager import RiskManager
from bot.strategy.base import Strategy


class MultiRunner:
    def __init__(
        self,
        source: CandleSource,
        universe: list[str],
        interval: str,
        candle_limit: int,
        strategy: Strategy,
        risk: RiskManager,
        broker: MultiPaperBroker,
        recorder: Recorder,
        dashboard_path: str,
        loop_seconds: int = 300,
        account_label: str = "paper-portfolio",
        refresh_s: int = 30,
    ) -> None:
        self._source = source
        self._universe = universe
        self._interval = interval
        self._limit = candle_limit
        self._strategy = strategy
        self._risk = risk
        self._broker = broker
        self._recorder = recorder
        self._dash = dashboard_path
        self._loop_seconds = loop_seconds
        self._account = account_label
        self._refresh = refresh_s
        self._stop = False
        self._last_day = None

    def _request_stop(self, *_args) -> None:
        if not self._stop:
            print("\n[shutdown] stop requested - finishing current tick...")
        self._stop = True

    def _refresh_dashboard(self, status: str) -> None:
        try:
            rep = report.compute(self._recorder.path)
            dashboard.render(rep, self._dash, self._account, status, self._refresh)
        except Exception as e:  # noqa: BLE001
            print(f"[dashboard] render failed: {type(e).__name__}: {e}")

    def _sleep(self) -> None:
        for _ in range(self._loop_seconds):
            if self._stop:
                return
            time.sleep(1)

    def _process_symbol(self, symbol: str, candles, meta, prices, now) -> str:
        features = build_features(candles)
        market = MarketContext(
            symbol=symbol, timestamp=now, mid_price=features.price,
            atr=features.atr if features.atr is not None else ZERO,
            spread_bps=meta.spread_bps, funding_rate=meta.funding_rate,
        )
        # Protective SL/TP first (no strategy/LLM needed).
        protective = self._broker.process_protective_orders(symbol, market.mid_price, now)
        if protective is not None and protective.filled:
            close_dec = Decision(
                schema_version="1.0", action=protective.action, symbol=symbol,
                confidence=ZERO, position_intent=PositionIntent.CLOSE,
                reasoning_summary=f"auto {protective.detail}",
            )
            v = RiskVerdict(approved=True, evaluated_at=now,
                            risk_config_version=self._risk.config.version, adjusted_decision=close_dec)
            acct = self._broker.snapshot_account(prices, now, symbol)
            self._recorder.record_tick(now, symbol, features, close_dec, v, protective, acct)
            return f"{symbol}:{protective.detail}"

        account = self._broker.snapshot_account(prices, now, symbol)
        try:
            decision = self._strategy.propose(features, account, market, now)
        except Exception as e:  # noqa: BLE001
            from bot.contracts.decision import hold_decision
            decision = hold_decision(symbol, f"strategy error: {e}")

        verdict = self._risk.evaluate(decision, account, market, now)
        if verdict.approved and not verdict.is_noop:
            ex = self._broker.execute(verdict.adjusted_decision, market, now)
        else:
            from bot.contracts.execution import ExecutionResult
            ex = ExecutionResult(filled=False, action=decision.action,
                                 detail="no-op (hold or rejected)", executed_at=now)

        acct_after = self._broker.snapshot_account(prices, now, symbol)
        self._recorder.record_tick(now, symbol, features, decision, verdict, ex, acct_after)
        tag = decision.action.value
        if ex.filled:
            tag += "!"
        elif decision.action.value != "HOLD" and not verdict.approved:
            tag += "x"  # proposed but risk-rejected
        return f"{symbol}:{tag}"

    def run(self, max_ticks: int | None = None) -> None:
        for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
            if sig is not None:
                with contextlib.suppress(ValueError, OSError):
                    signal.signal(sig, self._request_stop)

        print(f"[start] universe={self._universe} loop every {self._loop_seconds}s. "
              f"Dashboard: {self._dash}. Ctrl+C to stop cleanly.")
        self._refresh_dashboard("running")

        tick = 0
        try:
            while not self._stop:
                tick += 1
                now = datetime.now(tz=timezone.utc)

                # Fetch all symbols first to build a price map for portfolio equity.
                candles_map = {}
                prices: dict[str, Decimal] = {}
                meta = None
                for sym in self._universe:
                    try:
                        cs = self._source.fetch_candles(sym, self._interval, self._limit)
                        if cs:
                            candles_map[sym] = cs
                            prices[sym] = cs[-1].close
                            meta = self._source.latest_meta(sym)
                    except Exception as e:  # noqa: BLE001
                        print(f"[tick {tick}] fetch {sym} failed: {type(e).__name__}")

                if self._last_day is not None and now.date() != self._last_day and prices:
                    self._broker.new_day(prices)
                self._last_day = now.date()

                tags = []
                for sym, cs in candles_map.items():
                    try:
                        tags.append(self._process_symbol(sym, cs, meta, prices, now))
                    except Exception as e:  # noqa: BLE001
                        print(f"[tick {tick}] {sym} error: {type(e).__name__}: {e}")

                eq = self._broker.equity(prices) if prices else self._broker.balance_usdc
                print(f"[tick {tick}] {now:%H:%M:%S} equity={eq:.2f} | " + " ".join(tags))
                self._refresh_dashboard("running")

                if max_ticks is not None and tick >= max_ticks:
                    break
                self._sleep()
        except KeyboardInterrupt:
            self._request_stop()
        finally:
            self._refresh_dashboard("stopped")
            counts = self._recorder.counts()
            db_path = self._recorder.path
            self._recorder.close()
            print(f"[stopped] ran {tick} ticks. db={db_path} counts={counts}")
            print(f"[stopped] dashboard written: {self._dash}")
