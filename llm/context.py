from __future__ import annotations
from typing import TYPE_CHECKING, Optional

from data.market import MarketSnapshot
from data.news import NewsItem
from data.options import OptionsContext, OptionSnap
from state.portfolio import PositionRecord

if TYPE_CHECKING:
    from strategies.config import StrategyConfig
    from state.portfolio import PortfolioState, PositionRecord
    from universe.config import UniverseSymbol


def _fmt_snap(snap: Optional[OptionSnap]) -> str:
    if snap is None:
        return "  N/A"
    greeks = ""
    if snap.delta is not None:
        greeks = f"  delta={snap.delta}  gamma={snap.gamma}  theta={snap.theta}  vega={snap.vega}"
    return (
        f"  {snap.symbol}  strike={snap.strike}  bid={snap.bid}  ask={snap.ask}"
        f"  mid={snap.mid}  IV={snap.iv:.1%}  OI={snap.open_interest}{greeks}"
    )


def _fmt_position(p: "PositionRecord", live: dict | None = None) -> str:
    base = (
        f"  {p.occ_symbol}  qty={p.quantity}  entry=${p.entry_price}"
        f"  opened={p.opened_at[:10]}  expires={p.target_exit_date}"
        f"  ({p.action}  confidence={p.confidence:.2f})"
    )
    if live and p.occ_symbol in live:
        cur, unreal_pl, unreal_pct = live[p.occ_symbol]
        flag = "  *** STOP-LOSS ***" if unreal_pct < -0.30 else ""
        base += f"\n    LIVE: current=${cur:.2f}  unrealized=${unreal_pl:+.0f} ({unreal_pct:+.1%}){flag}"
    return base


def build_context(
    session: str,
    market: MarketSnapshot,
    options: OptionsContext,
    news: list[NewsItem],
    positions: list,                          # strategy+symbol-filtered PositionRecord list
    strategy: Optional["StrategyConfig"] = None,
    portfolio_state: Optional["PortfolioState"] = None,
    symbol_cfg: Optional["UniverseSymbol"] = None,
    live_prices: dict | None = None,          # {occ_symbol: (current_price, unrealized_pl, unrealized_plpc)}
) -> str:
    """Build the user-turn prompt. Strategy-aware when strategy is provided."""
    lines: list[str] = []

    # ── Header ────────────────────────────────────────────────────────────
    lines += [
        f"SESSION: {session.upper()}",
        f"TIME: {market.timestamp}",
        "",
    ]

    # ── Market data ───────────────────────────────────────────────────────
    direction = "▲" if market.change_pct >= 0 else "▼"
    lines += [
        "=== MARKET DATA ===",
        f"{market.symbol} price:   ${market.price}  {direction}{abs(market.change_pct):.2f}% vs prev close ${market.prev_close}",
        f"Today:       open={market.day_open}  high={market.day_high}  low={market.day_low}",
        f"Volume:      {market.volume:,}  (5-day avg: {int(market.avg_volume):,})",
    ]
    if market.vix_proxy is not None:
        lines.append(f"VIXY (VIX proxy): {market.vix_proxy}")
    lines.append("")

    # Daily bars — short gets today only, medium gets 5 days, long gets all available
    is_short  = strategy and strategy.name == "short"
    is_long   = strategy and strategy.name == "long"
    daily_bars = market.daily_bars[-1:] if is_short else market.daily_bars
    if daily_bars:
        label = "Today:" if is_short else f"{len(daily_bars)}-day daily bars:"
        lines.append(label)
        for b in daily_bars:
            chg = b["close"] - b["open"]
            lines.append(f"  {b['date']}  O={b['open']}  H={b['high']}  L={b['low']}  C={b['close']}  ({chg:+.2f})")
        lines.append("")

    # Intraday bars — long skips them (noise), others get recent bars
    if not is_long and market.intraday_bars:
        n_intra = 8 if is_short else 12
        lines.append("Recent 5-min bars (newest last):")
        for b in market.intraday_bars[-n_intra:]:
            lines.append(f"  {b['time']}  O={b['open']}  H={b['high']}  L={b['low']}  C={b['close']}")
        lines.append("")

    # ── Options chain ─────────────────────────────────────────────────────
    lines += [
        "=== OPTIONS CHAIN ===",
        f"Underlying: {options.underlying} @ ${options.underlying_price}",
        f"Target expiry: {options.expiration}  ({options.dte} DTE)",
        "",
        "ATM call:",
        _fmt_snap(options.atm_call),
        "ATM put:",
        _fmt_snap(options.atm_put),
        "",
    ]

    if options.nearby_calls:
        lines.append("Nearby calls (sorted by strike):")
        for s in options.nearby_calls:
            lines.append(_fmt_snap(s))
        lines.append("")

    if options.nearby_puts:
        lines.append("Nearby puts (sorted by strike):")
        for s in options.nearby_puts:
            lines.append(_fmt_snap(s))
        lines.append("")

    # ── Open positions (THIS STRATEGY + SYMBOL ONLY) ──────────────────────
    strat_label = f" [{strategy.name.upper()} / {market.symbol}]" if strategy else f" [{market.symbol}]"
    lines.append(f"=== OPEN OPTIONS POSITIONS{strat_label} ===")
    if positions:
        for p in positions:
            if isinstance(p, PositionRecord):
                lines.append(_fmt_position(p, live=live_prices))
            else:
                pnl_str = f"  unrealized_pnl={p.unrealized_pl}" if hasattr(p, "unrealized_pl") else ""
                lines.append(f"  {p.symbol}  qty={p.qty}  avg_entry={p.avg_entry_price}{pnl_str}")
    else:
        lines.append("  None")
    lines.append("")

    # ── Decision history for this strategy + symbol ───────────────────────
    if strategy and portfolio_state:
        recent = portfolio_state.get_recent_decisions(market.symbol, strategy.name, n=5)
        if recent:
            lines.append(f"=== RECENT {strategy.name.upper()}/{market.symbol} DECISIONS (newest first) ===")
            for d in recent:
                outcome_str = f"  → {d.outcome}" if d.outcome else "  → pending"
                pnl_str = f"  P&L=${d.pnl:+.2f}" if d.pnl is not None else ""
                lines.append(
                    f"  [{d.ts[:10]}] {d.action}  conf={d.confidence:.2f}"
                    f"  {d.market_outlook}{outcome_str}{pnl_str}"
                )
                lines.append(f"    reason: {d.reasoning[:120]}")
            lines.append("")

    # ── News ──────────────────────────────────────────────────────────────
    # Deduplicate by headline (API can return the same article multiple times
    # when it's tagged with multiple symbols all present in the query).
    seen: set[str] = set()
    news_deduped: list[NewsItem] = []
    for item in news:
        if item.headline not in seen:
            seen.add(item.headline)
            news_deduped.append(item)
    news = news_deduped

    # Short: last 6 items; long: macro-tagged only, last 8; medium: last 12
    if is_short:
        news_items = news[:6]
        news_label = "=== RECENT NEWS — last 6 items (short-term signals only) ==="
    elif is_long:
        macro_symbols: set[str] = {"SPY", "QQQ", "VIX", "MACRO", "DIA", "IWM"}
        macro_symbols.add(market.symbol)
        if symbol_cfg:
            macro_symbols.update(symbol_cfg.sector_etfs)
            macro_symbols.update(symbol_cfg.peers)
        news_items = [
            n for n in news
            if not n.symbols or any(s in macro_symbols for s in (n.symbols or []))
        ][:8]
        news_label = f"=== RECENT MACRO/SECTOR NEWS — {market.symbol} LONG ==="
    else:
        news_items = news[:12]
        news_label = "=== RECENT NEWS (newest first) ==="

    lines.append(news_label)
    for i, item in enumerate(news_items, 1):
        syms = ",".join(item.symbols) if item.symbols else "MACRO"
        lines.append(f"{i:2}. [{item.published_at}] [{syms}] {item.headline}")
        if item.summary:
            lines.append(f"    {item.summary[:200]}")
    lines.append("")

    # ── Task ──────────────────────────────────────────────────────────────
    if session == "open":
        session_note = "MARKET OPEN session. You may open new positions or close existing ones."
    else:
        session_note = "MARKET CLOSE session. Prefer closing profitable positions. Only open new if confidence >= 0.80."

    lines += [
        "=== TASK ===",
        session_note,
        "Based on all data above, output your trade decision as JSON.",
    ]

    return "\n".join(lines)
