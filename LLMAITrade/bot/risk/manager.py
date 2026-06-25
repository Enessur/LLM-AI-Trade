"""RiskManager — the single deterministic safety gate.

This is the most important module in the system. Properties it MUST keep:

  * Deterministic. Same inputs -> same verdict. No randomness, no I/O, no LLM.
  * Fail-closed. Anything it cannot verify -> reject (default deny).
  * Explainable. Every reject carries a reason; every clamp is recorded.
  * Isolated. It does NOT import anything from bot.llm. The LLM's words never
    influence control flow here — only the validated, typed fields are read.

The LLM's proposed size is treated as an upper bound of intent, never as truth:
the actual position size is recomputed from the risk budget and the stop
distance. The model can ask; the Risk Manager sizes.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from bot.common.money import ZERO, quantize_money, quantize_size
from bot.common.types import (
    RISK_INCREASING_INTENTS,
    RISK_REDUCING_INTENTS,
    Action,
    PositionIntent,
    RejectReason,
    Side,
)
from bot.config.risk_config import RiskConfig
from bot.contracts.decision import Decision
from bot.contracts.market import AccountState, MarketContext
from bot.contracts.verdict import AppliedCap, RiskVerdict


class RiskManager:
    def __init__(self, config: RiskConfig) -> None:
        self._config = config

    @property
    def config(self) -> RiskConfig:
        return self._config

    # ------------------------------------------------------------------ public
    def evaluate(
        self,
        decision: Decision,
        account: AccountState,
        market: MarketContext,
        now: datetime,
    ) -> RiskVerdict:
        # HOLD: nothing to execute. Trivially approved no-op.
        if decision.action == Action.HOLD:
            return self._approve(decision, now, caps=())

        # Risk-reducing actions (CLOSE / REDUCE) are ALWAYS permitted, even under
        # daily-loss or drawdown halts — you must always be able to de-risk.
        if decision.position_intent in RISK_REDUCING_INTENTS:
            return self._evaluate_reduce(decision, account, market, now)

        # Everything else must be a risk-increasing open/add.
        if decision.position_intent not in RISK_INCREASING_INTENTS:
            return self._reject(
                now, RejectReason.INCONSISTENT_INTENT,
                f"unhandled intent {decision.position_intent}",
            )

        return self._evaluate_open(decision, account, market, now)

    # ----------------------------------------------------------- reduce branch
    def _evaluate_reduce(
        self, decision: Decision, account: AccountState, market: MarketContext, now: datetime
    ) -> RiskVerdict:
        if not self._state_sane(account, market):
            return self._reject(now, RejectReason.INCONSISTENT_STATE, "account/market state invalid")
        # Must actually have a position to reduce/close.
        if account.position_for(decision.symbol) is None:
            return self._reject(
                now, RejectReason.INCONSISTENT_STATE,
                f"no open position for {decision.symbol} to reduce/close",
            )
        return self._approve(decision, now, caps=())

    # ------------------------------------------------------------- open branch
    def _evaluate_open(
        self, decision: Decision, account: AccountState, market: MarketContext, now: datetime
    ) -> RiskVerdict:
        cfg = self._config

        # 1. State sanity (fail-closed).
        if not self._state_sane(account, market):
            return self._reject(now, RejectReason.INCONSISTENT_STATE, "account/market state invalid")

        # 2. Drawdown halt (vs high-water mark).
        drawdown = (account.high_water_mark_usdc - account.equity_usdc) / account.high_water_mark_usdc
        if drawdown >= cfg.max_total_drawdown_pct:
            return self._reject(
                now, RejectReason.MAX_DRAWDOWN,
                f"drawdown {drawdown:.4f} >= {cfg.max_total_drawdown_pct}",
            )

        # 3. Daily loss halt (absolute OR percentage, whichever trips first).
        daily_loss = account.day_start_equity_usdc - account.equity_usdc
        daily_loss_pct = daily_loss / account.day_start_equity_usdc
        if daily_loss >= cfg.max_daily_loss_usdc or daily_loss_pct >= cfg.max_daily_loss_pct:
            return self._reject(
                now, RejectReason.DAILY_LOSS_LIMIT,
                f"daily loss {daily_loss} ({daily_loss_pct:.4f})",
            )

        # 4. Confidence threshold.
        if decision.confidence < cfg.min_confidence:
            return self._reject(
                now, RejectReason.LOW_CONFIDENCE,
                f"confidence {decision.confidence} < {cfg.min_confidence}",
            )

        # 5. Trade frequency.
        if account.trades_today >= cfg.max_trades_per_day:
            return self._reject(
                now, RejectReason.MAX_TRADES_PER_DAY,
                f"trades_today {account.trades_today} >= {cfg.max_trades_per_day}",
            )

        # 6. Cooldown since last trade.
        if account.last_trade_at is not None:
            elapsed = (now - account.last_trade_at).total_seconds()
            if elapsed < cfg.cooldown_seconds:
                return self._reject(
                    now, RejectReason.COOLDOWN_ACTIVE,
                    f"{elapsed:.0f}s since last trade < {cfg.cooldown_seconds}s",
                )

        # 7. Post-loss cooldown (anti-revenge-trading).
        if account.last_closed_trade_was_loss and account.last_closed_trade_at is not None:
            elapsed = (now - account.last_closed_trade_at).total_seconds()
            if elapsed < cfg.post_loss_cooldown_seconds:
                return self._reject(
                    now, RejectReason.POST_LOSS_COOLDOWN,
                    f"{elapsed:.0f}s since losing close < {cfg.post_loss_cooldown_seconds}s",
                )

        # 8. Pyramiding guard: reject ADD unless explicitly allowed (default off).
        if decision.position_intent == PositionIntent.ADD and not cfg.allow_add:
            return self._reject(
                now, RejectReason.MAX_OPEN_POSITIONS, "pyramiding (ADD) disabled"
            )

        # 8b. Position count (ADD targets an existing position, so it is exempt).
        intended_side = self._intended_side(decision, account)
        if decision.position_intent in (PositionIntent.OPEN_LONG, PositionIntent.OPEN_SHORT):
            if account.position_for(decision.symbol) is not None:
                return self._reject(
                    now, RejectReason.MAX_OPEN_POSITIONS,
                    f"already holding {decision.symbol}",
                )
            if len(account.open_positions) >= cfg.max_open_positions:
                return self._reject(
                    now, RejectReason.MAX_OPEN_POSITIONS,
                    f"{len(account.open_positions)} >= {cfg.max_open_positions}",
                )
        elif decision.position_intent == PositionIntent.ADD and (
            account.position_for(decision.symbol) is None or intended_side is None
        ):
            return self._reject(
                now, RejectReason.INCONSISTENT_STATE, "ADD without an existing position"
            )

        # 9. Market-condition filters.
        if market.atr_pct > cfg.max_atr_pct:
            return self._reject(
                now, RejectReason.VOLATILITY_FILTER,
                f"ATR {market.atr_pct:.4f} > {cfg.max_atr_pct}",
            )
        if market.spread_bps > cfg.max_spread_bps:
            return self._reject(
                now, RejectReason.SPREAD_FILTER, f"spread {market.spread_bps}bps > {cfg.max_spread_bps}"
            )
        if abs(market.funding_rate) > cfg.max_abs_funding_rate:
            return self._reject(
                now, RejectReason.FUNDING_FILTER,
                f"|funding| {abs(market.funding_rate)} > {cfg.max_abs_funding_rate}",
            )

        # 10. Stop-loss requirement + validity.
        entry = market.mid_price
        sl_check = self._validate_stop_loss(decision, entry, intended_side)
        if sl_check is not None:
            return self._reject(now, sl_check[0], sl_check[1])

        # 11. Take-profit requirement.
        if cfg.require_take_profit and decision.take_profit is None:
            return self._reject(now, RejectReason.MISSING_TAKE_PROFIT, "take_profit required")

        # 12. Risk budget for the day.
        remaining_budget = cfg.daily_risk_budget_usdc - account.risk_deployed_today_usdc
        if remaining_budget <= ZERO:
            return self._reject(
                now, RejectReason.RISK_BUDGET_EXHAUSTED,
                f"daily risk budget exhausted (deployed {account.risk_deployed_today_usdc})",
            )

        # 13. Sizing + caps (this is where CLAMP happens).
        return self._size_and_cap(decision, account, market, now, entry, remaining_budget)

    # --------------------------------------------------------------- sizing
    def _size_and_cap(
        self,
        decision: Decision,
        account: AccountState,
        market: MarketContext,
        now: datetime,
        entry: Decimal,
        remaining_budget: Decimal,
    ) -> RiskVerdict:
        cfg = self._config
        caps: list[AppliedCap] = []

        # Per-trade risk = min(pct of equity, absolute cap, remaining daily budget).
        risk_budget = min(
            cfg.max_risk_per_trade_pct * account.equity_usdc,
            cfg.max_risk_per_trade_usdc,
            remaining_budget,
        )

        # Risk-based sizing requires a stop distance. (SL is mandatory by default;
        # if absent, fall back to the model's notional intent.)
        if decision.stop_loss is not None:
            stop_distance = abs(entry - decision.stop_loss)
            if stop_distance <= ZERO:
                return self._reject(now, RejectReason.INVALID_STOP_LOSS, "zero stop distance")
            size_by_risk = risk_budget / stop_distance
            target_notional = size_by_risk * entry
        else:
            target_notional = decision.notional_usdc if decision.notional_usdc > ZERO else ZERO
            if target_notional <= ZERO:
                return self._reject(
                    now, RejectReason.SIZE_TOO_SMALL, "no stop and no notional to size from"
                )

        # Respect the model's requested notional as an UPPER bound of intent.
        if decision.notional_usdc > ZERO and decision.notional_usdc < target_notional:
            target_notional = decision.notional_usdc

        # Cap notional to the configured max.
        if target_notional > cfg.max_notional_usdc:
            if not cfg.clamp_instead_of_reject:
                return self._reject(
                    now, RejectReason.NOTIONAL_TOO_HIGH,
                    f"notional {target_notional} > {cfg.max_notional_usdc}",
                )
            caps.append(AppliedCap(
                field="notional_usdc", requested=quantize_money(target_notional),
                capped_to=cfg.max_notional_usdc, rule="max_notional_usdc",
            ))
            target_notional = cfg.max_notional_usdc

        # Clamp leverage.
        leverage = decision.leverage
        if leverage > cfg.max_leverage:
            if not cfg.clamp_instead_of_reject:
                return self._reject(
                    now, RejectReason.LEVERAGE_TOO_HIGH,
                    f"leverage {leverage} > {cfg.max_leverage}",
                )
            caps.append(AppliedCap(
                field="leverage", requested=Decimal(decision.leverage),
                capped_to=Decimal(cfg.max_leverage), rule="max_leverage",
            ))
            leverage = cfg.max_leverage

        # Margin constraint: required margin = notional / leverage must fit.
        max_notional_by_margin = account.available_margin_usdc * Decimal(leverage)
        if target_notional > max_notional_by_margin:
            if not cfg.clamp_instead_of_reject:
                return self._reject(
                    now, RejectReason.INSUFFICIENT_MARGIN,
                    f"notional {target_notional} needs more margin than available",
                )
            caps.append(AppliedCap(
                field="notional_usdc", requested=quantize_money(target_notional),
                capped_to=quantize_money(max_notional_by_margin), rule="available_margin",
            ))
            target_notional = max_notional_by_margin

        # Convert to size, cap by max_position_size, then recompute final notional.
        size = quantize_size(target_notional / entry)
        if size > cfg.max_position_size:
            caps.append(AppliedCap(
                field="size", requested=size,
                capped_to=cfg.max_position_size, rule="max_position_size",
            ))
            size = cfg.max_position_size

        final_notional = quantize_money(size * entry)

        # Final viability checks.
        if size <= ZERO or final_notional < cfg.min_order_notional_usdc:
            return self._reject(
                now, RejectReason.SIZE_TOO_SMALL,
                f"final notional {final_notional} < {cfg.min_order_notional_usdc}",
            )

        # Actual risk this trade commits (for logging / budget accounting).
        if decision.stop_loss is not None:
            final_risk = quantize_money(size * abs(entry - decision.stop_loss))
        else:
            final_risk = quantize_money(risk_budget)

        adjusted = decision.model_copy(update={
            "notional_usdc": final_notional,
            "leverage": leverage,
            "risk_usdc": final_risk,
        })
        return self._approve(adjusted, now, caps=tuple(caps))

    # --------------------------------------------------------------- helpers
    @staticmethod
    def _state_sane(account: AccountState, market: MarketContext) -> bool:
        return (
            account.equity_usdc > ZERO
            and account.day_start_equity_usdc > ZERO
            and account.high_water_mark_usdc > ZERO
            and account.available_margin_usdc >= ZERO
            and market.mid_price > ZERO
            and market.atr >= ZERO
        )

    @staticmethod
    def _intended_side(decision: Decision, account: AccountState) -> Side | None:
        if decision.position_intent == PositionIntent.OPEN_LONG:
            return Side.LONG
        if decision.position_intent == PositionIntent.OPEN_SHORT:
            return Side.SHORT
        if decision.position_intent == PositionIntent.ADD:
            pos = account.position_for(decision.symbol)
            return pos.side if pos else None
        return None

    def _validate_stop_loss(
        self, decision: Decision, entry: Decimal, side: Side | None
    ) -> tuple[RejectReason, str] | None:
        cfg = self._config
        if decision.stop_loss is None:
            if cfg.require_stop_loss:
                return (RejectReason.MISSING_STOP_LOSS, "stop_loss required")
            return None
        if side is None:
            return (RejectReason.INVALID_STOP_LOSS, "cannot determine position side")

        sl = decision.stop_loss
        # Correct side: long stops below entry, short stops above entry.
        if side == Side.LONG and sl >= entry:
            return (RejectReason.INVALID_STOP_LOSS, f"long SL {sl} not below entry {entry}")
        if side == Side.SHORT and sl <= entry:
            return (RejectReason.INVALID_STOP_LOSS, f"short SL {sl} not above entry {entry}")

        dist_pct = abs(entry - sl) / entry
        if dist_pct < cfg.min_stop_distance_pct or dist_pct > cfg.max_stop_distance_pct:
            return (
                RejectReason.STOP_DISTANCE_OUT_OF_BOUNDS,
                f"stop distance {dist_pct:.4f} outside "
                f"[{cfg.min_stop_distance_pct}, {cfg.max_stop_distance_pct}]",
            )
        return None

    def _approve(
        self, decision: Decision, now: datetime, caps: tuple[AppliedCap, ...]
    ) -> RiskVerdict:
        return RiskVerdict(
            approved=True,
            evaluated_at=now,
            risk_config_version=self._config.version,
            adjusted_decision=decision,
            reject_reason=RejectReason.NONE,
            applied_caps=caps,
        )

    def _reject(self, now: datetime, reason: RejectReason, detail: str) -> RiskVerdict:
        return RiskVerdict(
            approved=False,
            evaluated_at=now,
            risk_config_version=self._config.version,
            adjusted_decision=None,
            reject_reason=reason,
            reject_detail=detail,
        )
