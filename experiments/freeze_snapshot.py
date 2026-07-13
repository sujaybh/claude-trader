"""Freeze the market to a JSON snapshot every arm reads — and only this file.

Spec: experiments/design/01_FOUNDATION.md section 1.
Usage: python experiments/freeze_snapshot.py open|close
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import traceback
from datetime import datetime

import common

# Strategy DTE ranges (strategies/config.py values, frozen here so the snapshot
# schema never shifts if the live system's strategies change)
CHAIN_RANGES = {"short": (1, 3), "medium": (4, 14), "long": (15, 45)}


def _chain_to_json(ctx) -> dict:
    contracts = []
    for snap in list(ctx.nearby_calls) + list(ctx.nearby_puts):
        bid, ask = snap.bid or 0.0, snap.ask or 0.0
        mid = round((bid + ask) / 2, 4) if (bid > 0 and ask > 0) else None
        contracts.append({
            "occ": snap.symbol, "type": snap.option_type, "strike": snap.strike,
            "bid": bid, "ask": ask, "mid": mid,
            "iv": snap.iv, "delta": snap.delta, "gamma": snap.gamma,
            "theta": snap.theta, "vega": snap.vega,
            "open_interest": snap.open_interest,
        })
    return {"expiration": ctx.expiration, "dte": ctx.dte, "contracts": contracts}


def freeze(session: str) -> str:
    from config import Config
    from data.market import fetch_market_snapshot
    from data.news import fetch_news
    from data.options import fetch_options_context
    from universe.config import UNIVERSE

    cfg = Config.from_env()
    now = datetime.now(common.ET)
    date_str = now.strftime("%Y-%m-%d")

    # Full universe regardless of TRADE_UNIVERSE — Arm 0's diet does not shrink the league's data
    active = [s for s in UNIVERSE if s.enabled]
    print(f"Freezing {len(active)} tickers for {date_str} {session} ...")

    all_news_tickers = {"SPY", "QQQ"}
    for s in active:
        all_news_tickers.add(s.ticker)
        all_news_tickers.update(s.sector_etfs)
        all_news_tickers.update(s.peers)
    try:
        # ~3 headlines/ticker so a 50-name universe doesn't starve each symbol's
        # slice (the news-catalyst arms 2/8/9/10 depend on per-ticker headlines).
        news_limit = max(50, 3 * len(all_news_tickers))
        all_news = fetch_news(cfg, symbols=sorted(all_news_tickers), limit=news_limit)
    except Exception as e:
        print(f"WARNING: news fetch failed ({type(e).__name__}: {e}) — snapshot will have no news")
        all_news = []

    snapshot = {
        "ts": now.isoformat(),
        "date": date_str,
        "session": session,
        "vixy": None,
        "tickers": {},
    }

    for sym in active:
        ticker = sym.ticker
        try:
            market = fetch_market_snapshot(cfg, symbol=ticker)
        except Exception as e:
            print(f"  {ticker:<6} MARKET FETCH FAILED: {type(e).__name__}: {e} — skipped")
            continue

        if snapshot["vixy"] is None and market.vix_proxy is not None:
            snapshot["vixy"] = market.vix_proxy

        chains: dict = {}
        wanted = ["medium", "long"] + (["short"] if ticker == "SPY" else [])
        for name in wanted:
            dte_min, dte_max = CHAIN_RANGES[name]
            try:
                ctx = fetch_options_context(
                    cfg, market.price, underlying=ticker,
                    strike_radius_pct=sym.strike_radius_pct,
                    dte_min=dte_min, dte_max=dte_max,
                    expiry_schedule=sym.expiry_schedule,
                )
                chains[name] = _chain_to_json(ctx)
            except Exception as e:
                print(f"  {ticker:<6} chain '{name}' failed: {type(e).__name__}: {e}")

        relevant = {ticker} | set(sym.sector_etfs) | set(sym.peers) | {"SPY", "QQQ"}
        news = [
            {"ts": n.published_at, "headline": n.headline, "symbols": n.symbols}
            for n in all_news
            if not n.symbols or any(s in relevant for s in n.symbols)
        ]

        snapshot["tickers"][ticker] = {
            "price": market.price,
            "change_pct": market.change_pct,
            "daily_bars": market.daily_bars,
            "intraday_bars": market.intraday_bars,
            "chains": chains,
            "news": news,
        }
        n_contracts = sum(len(c["contracts"]) for c in chains.values())
        print(f"  {ticker:<6} price={market.price:<9} chains={list(chains.keys())} "
              f"contracts={n_contracts} news={len(news)}")

    os.makedirs(common.SNAPSHOTS_DIR, exist_ok=True)
    out_path = os.path.join(common.SNAPSHOTS_DIR, f"{date_str}_{session}.json")
    common.save_json(out_path, snapshot)
    print(f"Snapshot written: {out_path} ({len(snapshot['tickers'])} tickers, "
          f"VIXY={snapshot['vixy']})")
    return out_path


def main() -> int:
    ap = argparse.ArgumentParser(description="Freeze the market to a shared JSON snapshot")
    ap.add_argument("session", choices=["open", "close"], help="session label")
    args = ap.parse_args()
    try:
        path = freeze(args.session)
        common.log_run("freeze_snapshot.py", sys.argv[1:], True, os.path.basename(path))
        return 0
    except Exception as e:
        traceback.print_exc()
        common.log_run("freeze_snapshot.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
