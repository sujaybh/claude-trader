from __future__ import annotations
from typing import TYPE_CHECKING, Literal, Optional
from pydantic import BaseModel, field_validator

if TYPE_CHECKING:
    from strategies.config import StrategyConfig
    from state.portfolio import PortfolioState
    from universe.config import UniverseSymbol


BASE_SYSTEM_PROMPT = """You are a disciplined, risk-aware options trader.

ROLE
Analyze structured market and news data provided in each session, then output a single trading decision.

HARD RULES — never violate these:
1. Only trade options on the underlying specified in the MARKET DATA section. No other underlyings.
2. Target expiry within the DTE range specified for this strategy.
3. Target near-the-money strikes: delta between 0.35-0.65 for calls, -0.65 to -0.35 for puts.
4. Maximum 10 contracts per new position (strategy limits may be lower — see strategy addendum).
5. If existing positions exist with unrealized gain > 40%, prefer sell_to_close over opening new.
6. If VIXY (VIX proxy) > 30, only allow sell_to_close or hold. No new entries.
7. Never open a new position in the same direction as an existing one (no doubling up).
8. At market close session: lean toward taking profits or cutting losses, not opening new positions unless the signal is very strong (confidence >= 0.72).

CONFIDENCE GATE
Only recommend buy_call or buy_put if confidence meets the strategy minimum (see strategy addendum). Otherwise output hold.

OUTPUT FORMAT
Respond with ONLY a valid JSON object — no markdown, no commentary outside the JSON.

JSON schema (use null for fields that do not apply):
{
  "action": "buy_call" | "buy_put" | "sell_to_close" | "hold",
  "expiration": "YYYY-MM-DD",
  "strike": <number>,
  "quantity": <integer 1-5>,
  "order_type": "market" | "limit",
  "limit_price": <number or null>,
  "close_symbol": "<OCC symbol of position to close, or null>",
  "reasoning": "<concise trade thesis — key signals that drove the decision>",
  "confidence": <float 0.0–1.0>,
  "market_outlook": "bullish" | "bearish" | "neutral"
}

For hold: set action="hold" and all other fields except reasoning/confidence/market_outlook to null.
For sell_to_close: set close_symbol to the exact OCC symbol shown in YOUR OPEN POSITIONS section.
"""

# Backward-compatible alias used by tests and legacy call sites
SYSTEM_PROMPT = BASE_SYSTEM_PROMPT

_STRATEGY_ADDENDA = {
    "short": """
STRATEGY: SHORT (1-3 DTE)
You are managing short-duration momentum trades. These expire in 1-3 days.
- Theta decays extremely fast — only enter on strong, immediate conviction
- Require confidence >= 0.72
- Maximum 3 contracts, maximum 1 open position at a time
- Focus on: intraday price action, today's momentum, very recent news (<12h)
- Ignore multi-day macro themes — you won't hold that long
- At CLOSE sessions: almost always sell if profitable (overnight theta is brutal)
- ONLY sell_to_close positions listed in YOUR OPEN POSITIONS section
""",
    "medium": """
STRATEGY: MEDIUM (4-14 DTE)
You are managing weekly directional trades. These expire in 4-14 days.
- This is the core strategy — balanced conviction and flexibility
- Require confidence >= 0.60
- Maximum 8 contracts, maximum 2 open positions
- Focus on: 5-day trend, daily bars, news sentiment, options greeks
- Can hold overnight and across multiple sessions
- For individual stocks: be aware of earnings dates — if earnings are within 5 days,
  require confidence >= 0.85 or output hold (IV crush risk after earnings)
- ONLY sell_to_close positions listed in YOUR OPEN POSITIONS section
""",
    "long": """
STRATEGY: LONG (15-45 DTE)
You are managing macro thesis trades. These expire in 15-45 days.
- These are slow-moving directional bets on the broader trend
- Require confidence >= 0.55 (lower bar — more time to be right)
- Maximum 5 contracts, maximum 2 open positions
- Focus on: multi-week trend, macro/sector/earnings calendar, 10-day daily bars
- Completely ignore intraday noise — you're trading a 2-6 week thesis
- For individual stocks: if earnings are within 10 days, require confidence >= 0.85
  or output hold — earnings can invalidate a month-long thesis overnight
- At CLOSE sessions: only exit early if thesis is clearly broken (>25% loss)
  or you've captured >40% gain — otherwise hold
- ONLY sell_to_close positions listed in YOUR OPEN POSITIONS section
""",
}


_ETF_TICKERS = {"SPY", "QQQ", "IWM", "DIA", "SOXX", "SMH", "XLK", "SOXL", "SOXS"}


def build_system_prompt(
    strategy_config: "StrategyConfig",
    state: "PortfolioState",
    symbol: str = "SPY",
    symbol_cfg: Optional["UniverseSymbol"] = None,
) -> str:
    addendum = _STRATEGY_ADDENDA[strategy_config.name]

    # Inject stock-specific context for individual names (not broad ETFs)
    stock_note = ""
    if symbol not in _ETF_TICKERS:
        sector_note = ""
        if symbol_cfg and symbol_cfg.sector_etfs:
            sector_note = f" Sector ETFs: {', '.join(symbol_cfg.sector_etfs)}."
        stock_note = (
            f"\nUNDERLYING: {symbol} (individual semiconductor stock — higher volatility than SPY).\n"
            f"Sector correlation: SOXX/SMH moves strongly affect this stock.{sector_note}\n"
            "Earnings risk: check the news for upcoming earnings — reduce position size or hold if earnings\n"
            "are imminent (within the holding period). IV crush after earnings can wipe option value.\n"
        )

    from state.portfolio import _state_key
    key = _state_key(symbol, strategy_config.name)
    stats = state.stats.get(key)
    track_record = ""
    if stats and stats.trade_count > 0:
        track_record = (
            f"\nYour {strategy_config.name}/{symbol} track record: "
            f"{stats.trade_count} trades, "
            f"{stats.win_rate:.0%} win rate, "
            f"${stats.realized_pnl:+.2f} realized P&L."
        )
    return BASE_SYSTEM_PROMPT + stock_note + addendum + track_record


class TradeDecision(BaseModel):
    action: Literal["buy_call", "buy_put", "sell_to_close", "hold"]
    expiration: Optional[str] = None
    strike: Optional[float] = None
    quantity: Optional[int] = None
    order_type: Optional[Literal["market", "limit"]] = None
    limit_price: Optional[float] = None
    close_symbol: Optional[str] = None
    reasoning: str
    confidence: float
    market_outlook: Literal["bullish", "bearish", "neutral"]
    # Set by orchestrator after parsing — not required from LLM
    strategy: Optional[Literal["short", "medium", "long"]] = None
    underlying: Optional[str] = None
    expected_holding_days: Optional[int] = None

    @field_validator("confidence")
    @classmethod
    def clamp_confidence(cls, v: float) -> float:
        return max(0.0, min(1.0, v))

    @field_validator("quantity")
    @classmethod
    def clamp_quantity(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return v
        return max(1, min(5, v))
