from __future__ import annotations
import json
import logging
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

STATE_FILE = Path(__file__).parent / "portfolio.json"

_TICKER_RE = re.compile(r'^([A-Z.]+)\d')


def _ticker_from_occ(occ_symbol: str) -> str:
    """Extract underlying ticker from an OCC symbol (e.g. 'NVDA260530C00135000' → 'NVDA')."""
    m = _TICKER_RE.match(occ_symbol.upper())
    return m.group(1) if m else "UNKNOWN"


def _state_key(symbol: str, strategy: str) -> str:
    """Compound key for decision_history and stats: '{symbol}:{strategy}'."""
    return f"{symbol}:{strategy}"


@dataclass
class PositionRecord:
    occ_symbol: str
    strategy: str          # "short" | "medium" | "long"
    opened_at: str         # ISO 8601
    entry_price: float
    quantity: int
    target_exit_date: str  # option expiration YYYY-MM-DD
    action: str            # "buy_call" | "buy_put"
    reasoning: str
    confidence: float
    order_id: str
    symbol: str = ""       # underlying ticker (e.g. "NVDA"); defaults for backward compat


@dataclass
class DecisionRecord:
    ts: str
    session: str           # "open" | "close"
    strategy: str
    action: str
    reasoning: str
    confidence: float
    market_outlook: str
    symbol: str = ""       # underlying ticker; defaults for backward compat
    occ_symbol: Optional[str] = None   # set if a trade was placed
    entry_price: Optional[float] = None
    outcome: Optional[str] = None      # "profit"|"loss"|"expired"|"closed_early"|None
    pnl: Optional[float] = None


@dataclass
class StrategyStats:
    realized_pnl: float = 0.0
    trade_count: int = 0
    win_count: int = 0

    @property
    def win_rate(self) -> float:
        return self.win_count / self.trade_count if self.trade_count > 0 else 0.0


@dataclass
class PortfolioState:
    last_updated: str
    positions: list[PositionRecord] = field(default_factory=list)
    # Keyed by "{symbol}:{strategy}", capped at last 10 per key
    decision_history: dict[str, list[DecisionRecord]] = field(default_factory=dict)
    stats: dict[str, StrategyStats] = field(default_factory=dict)

    # ── Query ──────────────────────────────────────────────────────────────

    def get_positions(self, symbol: str, strategy: str) -> list[PositionRecord]:
        return [p for p in self.positions if p.strategy == strategy and p.symbol == symbol]

    def get_occ_symbols(self, symbol: str, strategy: str) -> set[str]:
        return {p.occ_symbol for p in self.positions if p.strategy == strategy and p.symbol == symbol}

    def get_all_occ_symbols(self) -> set[str]:
        return {p.occ_symbol for p in self.positions}

    def get_recent_decisions(self, symbol: str, strategy: str, n: int = 5) -> list[DecisionRecord]:
        key = _state_key(symbol, strategy)
        history = self.decision_history.get(key, [])
        return list(reversed(history))[:n]

    def total_open_positions(self) -> int:
        return len(self.positions)

    def open_positions_for_symbol(self, symbol: str) -> int:
        return len([p for p in self.positions if p.symbol == symbol])

    # ── Mutations ──────────────────────────────────────────────────────────

    def add_position(self, pos: PositionRecord) -> None:
        if pos.occ_symbol not in self.get_all_occ_symbols():
            self.positions.append(pos)
        self._ensure_symbol_strategy(pos.symbol, pos.strategy)

    def close_position(
        self,
        occ_symbol: str,
        pnl: float = 0.0,
        outcome: str = "closed",
    ) -> Optional[PositionRecord]:
        for i, p in enumerate(self.positions):
            if p.occ_symbol == occ_symbol:
                closed = self.positions.pop(i)
                key = _state_key(closed.symbol, closed.strategy)
                stats = self._ensure_symbol_strategy(closed.symbol, closed.strategy)
                stats.realized_pnl = round(stats.realized_pnl + pnl, 2)
                stats.trade_count += 1
                if pnl > 0:
                    stats.win_count += 1
                # Mark the matching pending decision as closed
                for dec in reversed(self.decision_history.get(key, [])):
                    if dec.occ_symbol == occ_symbol and dec.outcome is None:
                        dec.outcome = outcome
                        dec.pnl = round(pnl, 2)
                        break
                return closed
        log.warning("close_position: %s not found in state", occ_symbol)
        return None

    def add_decision(self, symbol: str, strategy: str, decision: DecisionRecord) -> None:
        self._ensure_symbol_strategy(symbol, strategy)
        key = _state_key(symbol, strategy)
        history = self.decision_history.setdefault(key, [])
        history.append(decision)
        if len(history) > 10:
            self.decision_history[key] = history[-10:]

    def _ensure_symbol_strategy(self, symbol: str, strategy: str) -> StrategyStats:
        key = _state_key(symbol, strategy)
        if key not in self.stats:
            self.stats[key] = StrategyStats()
        self.decision_history.setdefault(key, [])
        return self.stats[key]

    # ── Persistence ────────────────────────────────────────────────────────

    def save(self, path: Path = STATE_FILE) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "last_updated": self.last_updated,
            "positions": [asdict(p) for p in self.positions],
            "decision_history": {
                k: [asdict(d) for d in v]
                for k, v in self.decision_history.items()
            },
            "stats": {
                k: {
                    "realized_pnl": v.realized_pnl,
                    "trade_count": v.trade_count,
                    "win_count": v.win_count,
                }
                for k, v in self.stats.items()
            },
        }
        path.write_text(json.dumps(data, indent=2))

    @classmethod
    def load(cls, path: Path = STATE_FILE) -> "PortfolioState":
        if not path.exists():
            log.info("No state file at %s — starting fresh", path)
            return cls.empty()
        try:
            data = json.loads(path.read_text())

            # Positions: add symbol field with SPY default for old records
            positions = []
            for p in data.get("positions", []):
                p_data = dict(p)
                if "symbol" not in p_data or not p_data["symbol"]:
                    p_data["symbol"] = _ticker_from_occ(p_data.get("occ_symbol", "")) or "SPY"
                positions.append(PositionRecord(**p_data))

            # decision_history: migrate old bare strategy keys → "SPY:{strategy}"
            raw_history = data.get("decision_history", {})
            migrated_history: dict[str, list[DecisionRecord]] = {}
            for k, v in raw_history.items():
                new_key = k if ":" in k else f"SPY:{k}"
                migrated_history[new_key] = [
                    DecisionRecord(**{**d, "symbol": d.get("symbol") or "SPY"})
                    for d in v
                ]

            # stats: migrate old bare strategy keys → "SPY:{strategy}"
            raw_stats = data.get("stats", {})
            migrated_stats: dict[str, StrategyStats] = {}
            for k, v in raw_stats.items():
                new_key = k if ":" in k else f"SPY:{k}"
                migrated_stats[new_key] = StrategyStats(**v)

            return cls(
                last_updated=data.get("last_updated", ""),
                positions=positions,
                decision_history=migrated_history,
                stats=migrated_stats,
            )
        except Exception as e:
            log.error("Failed to load state: %s — starting fresh", e)
            return cls.empty()

    @classmethod
    def empty(cls) -> "PortfolioState":
        return cls(last_updated="")


def reconcile_state(
    state: PortfolioState,
    trading_client,
    journal,
) -> None:
    """Compare state positions against Alpaca actuals. Mark anything closed."""
    from alpaca.trading.enums import AssetClass

    alpaca_positions = trading_client.get_all_positions()
    alpaca_symbols = {
        p.symbol for p in alpaca_positions
        if p.asset_class == AssetClass.US_OPTION
    }
    alpaca_by_symbol = {
        p.symbol: p for p in alpaca_positions
        if p.asset_class == AssetClass.US_OPTION
    }

    # Positions in state but no longer in Alpaca → expired or closed externally
    for pos in list(state.positions):
        if pos.occ_symbol not in alpaca_symbols:
            log.info(
                "Reconcile: %s (%s) no longer in Alpaca — marking closed",
                pos.occ_symbol, pos.strategy,
            )
            state.close_position(pos.occ_symbol, pnl=0.0, outcome="expired_or_external")
            journal.log_event("position_reconciled", {
                "occ_symbol": pos.occ_symbol,
                "strategy": pos.strategy,
                "reason": "not_in_alpaca",
            })

    # Positions in Alpaca but not tracked in state → manual trade, add as unknown
    state_symbols = state.get_all_occ_symbols()
    for symbol, ap in alpaca_by_symbol.items():
        if symbol not in state_symbols:
            log.warning("Reconcile: %s in Alpaca but not in state — adding as unknown", symbol)
            state.add_position(PositionRecord(
                occ_symbol=symbol,
                symbol=_ticker_from_occ(symbol),
                strategy="unknown",
                opened_at=datetime.now().isoformat(),
                entry_price=float(ap.avg_entry_price or 0),
                quantity=int(float(ap.qty)),
                target_exit_date="",
                action="unknown",
                reasoning="Added by reconciler — opened outside system",
                confidence=0.0,
                order_id="",
            ))
            journal.log_event("position_reconciled", {
                "occ_symbol": symbol,
                "strategy": "unknown",
                "reason": "found_in_alpaca_not_in_state",
            })
