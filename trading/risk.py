from __future__ import annotations
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Optional

from config import Config
from data.market import MarketSnapshot
from data.options import _parse_occ
from llm.prompts import TradeDecision
from state.portfolio import PositionRecord

if TYPE_CHECKING:
    from strategies.config import StrategyConfig
    from state.portfolio import PortfolioState

log = logging.getLogger(__name__)


@dataclass
class RiskResult:
    passed: bool
    reason: str
    checks: dict[str, Any]


def _occ_symbol(pos) -> str:
    """Works for both PositionRecord (state) and Alpaca position objects."""
    return pos.occ_symbol if isinstance(pos, PositionRecord) else pos.symbol


class RiskChecker:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    def check(
        self,
        decision: TradeDecision,
        market: MarketSnapshot,
        positions: list,
        strategy: Optional["StrategyConfig"] = None,
        portfolio_state: Optional["PortfolioState"] = None,
    ) -> dict:
        checks: dict[str, Any] = {}
        cfg = self.cfg

        # Thresholds: use strategy config when provided, else global config
        min_confidence = strategy.confidence_threshold if strategy else cfg.min_confidence
        max_contracts  = strategy.max_contracts        if strategy else cfg.max_contracts_per_trade

        if decision.action == "hold":
            return RiskResult(passed=True, reason="hold", checks={}).__dict__

        # ── sell_to_close: symbol must belong to THIS strategy's positions ──
        # This is the hard guarantee preventing cross-strategy sells.
        if decision.action == "sell_to_close":
            if not decision.close_symbol:
                return self._fail("sell_to_close requires close_symbol", checks)
            strategy_symbols = {_occ_symbol(p) for p in positions}
            if decision.close_symbol not in strategy_symbols:
                label = f"[{strategy.name}]" if strategy else "[global]"
                return self._fail(
                    f"{decision.close_symbol} not in {label} positions: {strategy_symbols}",
                    checks,
                )
            return RiskResult(passed=True, reason="sell_to_close validated", checks={}).__dict__

        # ── Buy checks ────────────────────────────────────────────────────
        checks["confidence"] = decision.confidence
        if decision.confidence < min_confidence:
            return self._fail(
                f"confidence {decision.confidence:.2f} < threshold {min_confidence}",
                checks,
            )

        checks["vix_proxy"] = market.vix_proxy
        if market.vix_proxy is not None and market.vix_proxy > cfg.max_vix:
            return self._fail(
                f"VIXY {market.vix_proxy} exceeds max_vix {cfg.max_vix}",
                checks,
            )

        checks["quantity"] = decision.quantity
        if decision.quantity and decision.quantity > max_contracts:
            return self._fail(
                f"quantity {decision.quantity} exceeds {strategy.name if strategy else 'global'} limit {max_contracts}",
                checks,
            )

        # No doubling up within this strategy
        action_direction = "call" if decision.action == "buy_call" else "put"
        for p in positions:
            sym = _occ_symbol(p)
            parsed = _parse_occ(sym.upper())
            if parsed is None:
                continue
            if parsed[0] == action_direction:
                return self._fail(
                    f"Existing {action_direction} position {sym} in this strategy — no doubling up",
                    checks,
                )

        # Max open positions per strategy
        if strategy and len(positions) >= strategy.max_open_positions:
            return self._fail(
                f"{strategy.name} already has {len(positions)}/{strategy.max_open_positions} open positions",
                checks,
            )

        # Directional concentration cap: no more than 8 contracts of the same type across the whole portfolio
        if portfolio_state is not None:
            direction = "call" if decision.action == "buy_call" else "put"
            total_directional_qty = 0
            for p in portfolio_state.positions:
                parsed = _parse_occ(p.occ_symbol.upper())
                if parsed and parsed[0] == direction:
                    total_directional_qty += p.quantity
            if total_directional_qty + (decision.quantity or 1) > 8:
                return self._fail(
                    f"Portfolio already has {total_directional_qty} {direction} contracts open — "
                    f"adding {decision.quantity or 1} would exceed concentration cap of 8",
                    checks,
                )

        # Portfolio-level caps (global total and per-symbol)
        if portfolio_state is not None:
            total = portfolio_state.total_open_positions()
            if total >= cfg.max_total_positions:
                return self._fail(
                    f"Portfolio at capacity: {total}/{cfg.max_total_positions} total open positions",
                    checks,
                )
            symbol = decision.underlying or "SPY"
            symbol_count = portfolio_state.open_positions_for_symbol(symbol)
            if symbol_count >= cfg.max_positions_per_symbol:
                return self._fail(
                    f"{symbol} at cap: {symbol_count}/{cfg.max_positions_per_symbol} positions",
                    checks,
                )

        # Estimated cost gate
        if decision.strike is not None:
            estimated_premium = decision.strike * 0.015
            estimated_cost = estimated_premium * 100 * (decision.quantity or 1)
            checks["estimated_cost"] = round(estimated_cost, 2)
            if estimated_cost > cfg.max_position_value:
                return self._fail(
                    f"Estimated cost ${estimated_cost:.0f} exceeds max ${cfg.max_position_value:.0f}",
                    checks,
                )

        checks["all_passed"] = True
        return RiskResult(passed=True, reason="all checks passed", checks=checks).__dict__

    @staticmethod
    def _fail(reason: str, checks: dict) -> dict:
        log.warning("Risk check failed: %s", reason)
        return RiskResult(passed=False, reason=reason, checks=checks).__dict__
