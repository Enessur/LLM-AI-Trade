"""End-to-end demo of the LLM decision path - WITHOUT a real key or network.

Uses a tiny price-aware MockProvider that reads the price out of the prompt and
emits a relative-stop long proposal, so you can watch the full LLM pipeline
(prompt -> provider -> parse -> Risk Manager -> Paper Broker) run offline.

To use the REAL model instead, set GEMINI_API_KEY and swap the provider:

    from bot.llm.provider.gemini import GeminiProvider
    provider = GeminiProvider(LlmConfig())

Run:  python scripts/run_llm_demo.py
"""

from __future__ import annotations

import os
import re
from decimal import Decimal
from pathlib import Path

from bot.config.risk_config import load_risk_config
from bot.execution.paper import PaperBroker, PaperConfig
from bot.llm.config import LlmConfig
from bot.llm.provider.base import LLMProvider, ProviderResponse
from bot.llm.ratelimit import RateLimiter
from bot.llm.strategy import LlmStrategy
from bot.marketdata.synthetic import SyntheticCandleSource
from bot.orchestrator.tick import run_tick
from bot.persistence.recorder import Recorder
from bot.risk.manager import RiskManager

SYMBOL = "BTC"
WARMUP = 60


class PriceAwareMockProvider(LLMProvider):
    """DEMO ONLY: fakes a model by reading price from the prompt and proposing a
    long with a 1% stop / 2% target. Stands in for a real LLM offline."""

    def generate(self, system_prompt: str, user_prompt: str) -> ProviderResponse:
        m = re.search(r"price=([0-9.]+)", user_prompt)
        if not m:
            return ProviderResponse(raw_text='{"schema_version":"1.0","action":"HOLD",'
                                    '"symbol":"BTC","confidence":0,"position_intent":"NONE",'
                                    '"reasoning_summary":"no price"}', model="mock")
        price = Decimal(m.group(1))
        sl = (price * Decimal("0.99")).quantize(Decimal("0.01"))
        tp = (price * Decimal("1.02")).quantize(Decimal("0.01"))
        text = (
            f'{{"schema_version":"1.0","action":"BUY","symbol":"BTC","confidence":0.7,'
            f'"position_intent":"OPEN_LONG","notional_usdc":150,"risk_usdc":5,"leverage":2,'
            f'"stop_loss":{sl},"take_profit":{tp},"time_in_force":"GTC",'
            f'"reasoning_summary":"demo long"}}'
        )
        return ProviderResponse(raw_text=text, model="mock", total_tokens=50)


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    risk_cfg = load_risk_config(root / "bot/config/default_risk.yaml")
    llm_cfg = LlmConfig()

    source = SyntheticCandleSource(
        seed=11, base_price=Decimal("100000"), n=300,
        drift_bps_per_bar=Decimal("2"), vol_bps=Decimal("45"), spread_bps=Decimal("1"),
    )
    series = source.fetch_candles(SYMBOL, "5m", 300)
    meta = source.latest_meta(SYMBOL)

    broker = PaperBroker(PaperConfig(starting_balance_usdc=Decimal("1000")))
    risk = RiskManager(risk_cfg)
    strategy = LlmStrategy(PriceAwareMockProvider(), llm_cfg, risk_cfg,
                           RateLimiter(llm_cfg.rpm_limit, llm_cfg.rpd_limit))

    db_path = os.environ.get("DEMO_DB", str(root / "data/llm_demo.sqlite"))
    recorder = Recorder(db_path)

    fills = 0
    for i in range(WARMUP, len(series)):
        window = series[: i + 1]
        res = run_tick(window, meta, SYMBOL, strategy, risk, broker, window[-1].open_time, recorder)
        if res.execution.filled:
            fills += 1

    final_equity = broker.equity(series[-1].close)
    print("=== LLM (mock) demo complete ===")
    print(f"ticks run     : {len(series) - WARMUP}")
    print(f"fills         : {fills}")
    print(f"final equity  : {final_equity:.2f}")
    print(f"net PnL       : {final_equity - Decimal('1000'):.2f}")
    print(f"db counts     : {recorder.counts()}")
    print(f"db file       : {db_path}")
    recorder.close()


if __name__ == "__main__":
    main()
