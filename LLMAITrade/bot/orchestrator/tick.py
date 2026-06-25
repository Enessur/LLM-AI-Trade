"""Orchestrator - runs ONE decision cycle, in the fixed safe order:

  candles -> features -> market context -> account snapshot -> strategy proposal
          -> Risk Manager -> (only if approved) Execution -> record everything

Fail-safe: if data is missing or anything upstream fails, the decision becomes a
HOLD and the tick is still recorded. The Risk Manager always sits between the
proposal and execution; the broker is never called with a raw proposal.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from bot.common.money import ZERO
from bot.common.types import PositionIntent
from bot.contracts.decision import Decision, hold_decision
from bot.contracts.execution import ExecutionResult
from bot.contracts.market import AccountState, Candle, MarketContext
from bot.contracts.verdict import RiskVerdict
from bot.execution.base import Broker
from bot.features.engine import FeatureConfig, FeatureSet, build_features
from bot.marketdata.base import CandleSource, MarketMeta
from bot.persistence.recorder import Recorder
from bot.risk.manager import RiskManager
from bot.strategy.base import Strategy


@dataclass(frozen=True)
class TickResult:
    decision: Decision
    verdict: RiskVerdict
    execution: ExecutionResult
    account: AccountState
    features: FeatureSet


def run_tick(
    candles: list[Candle],
    meta: MarketMeta,
    symbol: str,
    strategy: Strategy,
    risk: RiskManager,
    broker: Broker,
    now: datetime,
    recorder: Recorder | None = None,
    feature_cfg: FeatureConfig | None = None,
) -> TickResult:
    features = build_features(candles, feature_cfg)
    market = MarketContext(
        symbol=symbol,
        timestamp=now,
        mid_price=features.price,
        atr=features.atr if features.atr is not None else ZERO,
        spread_bps=meta.spread_bps,
        funding_rate=meta.funding_rate,
    )

    # Protective stop-loss / take-profit fire FIRST, independent of the strategy.
    # If one triggers, that is this tick's action; we do not also open anything.
    protective = broker.process_protective_orders(market.mid_price, now)
    if protective is not None and protective.filled:
        close_dec = Decision(
            schema_version="1.0", action=protective.action, symbol=symbol,
            confidence=ZERO, position_intent=PositionIntent.CLOSE,
            reasoning_summary=f"auto {protective.detail}",
        )
        auto_verdict = RiskVerdict(
            approved=True, evaluated_at=now,
            risk_config_version=risk.config.version, adjusted_decision=close_dec,
        )
        account_after = broker.snapshot_account(market.mid_price, now)
        if recorder is not None:
            recorder.record_tick(now, symbol, features, close_dec, auto_verdict, protective, account_after)
        return TickResult(close_dec, auto_verdict, protective, account_after, features)

    account = broker.snapshot_account(market.mid_price, now)

    # Strategy must never raise into the pipeline; treat any failure as HOLD.
    try:
        decision = strategy.propose(features, account, market, now)
    except Exception as exc:  # noqa: BLE001 - fail-safe boundary
        decision = hold_decision(symbol, f"strategy error: {exc}")

    verdict = risk.evaluate(decision, account, market, now)

    if verdict.approved and not verdict.is_noop:
        execution = broker.execute(verdict.adjusted_decision, market, now)
    else:
        execution = ExecutionResult(
            filled=False, action=decision.action,
            detail="no-op (hold or rejected)", executed_at=now,
        )

    account_after = broker.snapshot_account(market.mid_price, now)
    if recorder is not None:
        recorder.record_tick(now, symbol, features, decision, verdict, execution, account_after)

    return TickResult(decision, verdict, execution, account_after, features)


def run_once(
    source: CandleSource,
    symbol: str,
    interval: str,
    candle_limit: int,
    strategy: Strategy,
    risk: RiskManager,
    broker: Broker,
    now: datetime,
    recorder: Recorder | None = None,
    feature_cfg: FeatureConfig | None = None,
) -> TickResult | None:
    """Fetch + run a single tick. Returns None (and does nothing) if data fetch
    fails - the caller should treat that as 'no action this tick'."""
    try:
        candles = source.fetch_candles(symbol, interval, candle_limit)
        meta = source.latest_meta(symbol)
    except Exception:  # noqa: BLE001 - data failure -> skip tick (fail-safe)
        return None
    if not candles:
        return None
    return run_tick(candles, meta, symbol, strategy, risk, broker, now, recorder, feature_cfg)
