"""LiveRunner - the always-on loop. Runs one tick every loop_seconds, rewrites
the HTML dashboard after each tick, and shuts down cleanly on Ctrl+C.

Clean shutdown: a SIGINT/SIGTERM sets a flag; the current tick finishes, the
final dashboard is written, the recorder is flushed/closed, and a summary is
printed. No tick is ever left half-done, and the DB is always consistent.

The loop is strictly sequential (one tick at a time) - no overlapping ticks.
Per-tick errors are logged and swallowed so a transient data/LLM hiccup never
kills the bot; the decision layer already fails safe to HOLD.
"""

from __future__ import annotations

import contextlib
import signal
import time
from datetime import datetime, timezone

from bot.analytics import dashboard, report
from bot.execution.base import Broker
from bot.marketdata.base import CandleSource
from bot.orchestrator.tick import run_once
from bot.persistence.recorder import Recorder
from bot.risk.manager import RiskManager
from bot.strategy.base import Strategy


class LiveRunner:
    def __init__(
        self,
        source: CandleSource,
        symbol: str,
        interval: str,
        candle_limit: int,
        strategy: Strategy,
        risk: RiskManager,
        broker: Broker,
        recorder: Recorder,
        dashboard_path: str,
        loop_seconds: int = 300,
        account_label: str = "paper-bot",
        refresh_s: int = 30,
    ) -> None:
        self._source = source
        self._symbol = symbol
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

    def _request_stop(self, *_args) -> None:
        if not self._stop:
            print("\n[shutdown] stop requested - finishing current tick...")
        self._stop = True

    def _refresh_dashboard(self, status: str) -> None:
        try:
            rep = report.compute(self._recorder.path)
            dashboard.render(rep, self._dash, self._account, status, self._refresh)
        except Exception as e:  # noqa: BLE001 - dashboard must never kill the loop
            print(f"[dashboard] render failed: {type(e).__name__}: {e}")

    def _sleep(self) -> None:
        for _ in range(self._loop_seconds):
            if self._stop:
                return
            time.sleep(1)

    def run(self, max_ticks: int | None = None) -> None:
        for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
            if sig is not None:
                with contextlib.suppress(ValueError, OSError):
                    signal.signal(sig, self._request_stop)

        print(f"[start] {self._symbol} loop every {self._loop_seconds}s. "
              f"Dashboard: {self._dash}. Ctrl+C to stop cleanly.")
        self._refresh_dashboard("running")

        tick = 0
        try:
            while not self._stop:
                tick += 1
                now = datetime.now(tz=timezone.utc)
                try:
                    res = run_once(
                        self._source, self._symbol, self._interval, self._limit,
                        self._strategy, self._risk, self._broker, now, self._recorder,
                    )
                    if res is None:
                        print(f"[tick {tick}] no data - skipped (fail-safe)")
                    else:
                        eq = self._broker.snapshot_account(res.features.price, now).equity_usdc
                        print(f"[tick {tick}] {now:%H:%M:%S} "
                              f"action={res.decision.action.value} "
                              f"approved={res.verdict.approved} "
                              f"filled={res.execution.filled} equity={eq}")
                except Exception as e:  # noqa: BLE001 - never crash the loop
                    print(f"[tick {tick}] error: {type(e).__name__}: {e}")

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
