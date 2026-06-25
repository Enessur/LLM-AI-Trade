# LLM AI Trade — Safety Core (MVP, Faz 0–1)

AI-assisted crypto trading bot for Hyperliquid. **Core principle: the LLM only
*proposes* decisions; a deterministic Risk Manager decides whether anything
executes.** This repo currently contains the deterministic safety core only —
**no LLM, no exchange, no live trading.**

## Why this exists first

Most money lost by bots like this is lost to execution/state/risk bugs, not bad
model calls. So we build and fully test the safety skeleton before adding the
LLM. This milestone is the part that can lose money — built and tested in
isolation, with zero market risk.

## What's in here (this milestone)

```
bot/
  common/      money (Decimal discipline) + shared enums
  contracts/   Decision (LLM proposal, strict schema), AccountState, MarketContext, RiskVerdict
  config/      RiskConfig (all limits, versioned) + default_risk.yaml
  risk/        RiskManager — the deterministic safety gate
tests/         positive + negative tests for every risk rule
```

What is intentionally **not** here yet: Market Data Collector, Indicator Engine,
Prompt Builder, LLM provider, Decision Engine, Paper Broker, Execution, Analytics.
Those come next (see the architecture doc).

## Design invariants (enforced)

- **Floats are forbidden** for money. Everything is `Decimal`. `to_decimal()`
  rejects floats so precision bugs can't sneak in.
- **Risk Manager is deterministic, fail-closed, and isolated.** No randomness,
  no I/O, no `bot.llm` import. Anything it can't verify → reject.
- **The model's size is an upper bound, not truth.** Position size is recomputed
  from the risk budget and stop distance.
- **De-risking is always allowed.** CLOSE/REDUCE pass even under loss/drawdown halts.
- **Every reject has a reason; every clamp is recorded.** Full auditability.

## Setup & test

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                            # run the safety-core test suite
ruff check .                      # lint
```

## Risk limits

All limits live in `bot/config/default_risk.yaml`, versioned. The version is
stamped onto every verdict, so you can always answer "which rules governed this
trade?". Edit the YAML, never hardcode limits in logic.

## Run the end-to-end paper demo (no LLM, no network)

```bash
python scripts/run_paper_demo.py
```

Replays a deterministic synthetic market through the full pipeline
(features -> dummy strategy -> Risk Manager -> Paper Broker -> SQLite) and writes
`data/paper_demo.sqlite`. Override the DB path with the `DEMO_DB` env var.

## Pipeline modules (LLM-free, complete)

```
marketdata/   CandleSource interface, synthetic source (tests), Hyperliquid read-only source
features/     indicators (RSI/EMA/MACD/ATR/volume) + feature engine (regime/trend)
strategy/     Strategy interface + DummyStrategy (deterministic stand-in for the LLM)
execution/    Broker interface + PaperBroker (fees, slippage, protective SL/TP)
persistence/  SQLite recorder (every tick logged)
orchestrator/ run_tick: the fixed safe order, with fail-safe HOLD
```

The `Strategy` interface is the seam where the LLM Decision Engine will plug in
later - it returns a `Decision` exactly like `DummyStrategy` does, so nothing
downstream changes.

## LLM layer (provider-agnostic, free-tier aware)

```
llm/provider/   LLMProvider interface + MockProvider (tests) + GeminiProvider (BYOK)
llm/ratelimit   RPM + RPD limiter, midnight-Pacific reset; quota exhausted -> HOLD
llm/prompt      deterministic system/user prompt builder
llm/strategy    LlmStrategy(Strategy): rate-limit -> prompt -> provider -> parse -> HOLD on any failure
llm/config      LlmConfig (defaults to gemini-2.5-flash-lite for the free tier)
```

Free-tier note: a 5-minute loop is ~288 requests/day. That fits flash-lite
(~1000 RPD) but NOT flash (~250 RPD). Defaults target flash-lite, and the bot
counts its own requests so it stops calling (HOLD) before hitting the quota.

Run the LLM path offline (no key, mock provider):

```bash
python scripts/run_llm_demo.py
```

Use the real model (BYOK):

```bash
# PowerShell
$env:GEMINI_API_KEY = "your-key"
```

then construct `GeminiProvider(LlmConfig())` in place of the mock (see
`scripts/run_llm_demo.py`). The key is read from the env, never logged or stored.

## Status

- Safety core (contracts, config, Risk Manager) - done.
- Paper pipeline (market data, indicators, paper broker, persistence,
  orchestrator, dummy strategy) - done.
- LLM layer (provider-agnostic + Gemini adapter + rate limiter + prompt builder
  + LlmStrategy) - done.
- 81 tests passing, lint clean.
- Next: Hyperliquid testnet broker (same Broker interface) with idempotency
  (cloid) + state reconciliation, then a small analytics view over the SQLite log.
