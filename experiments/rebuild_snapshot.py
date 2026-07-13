"""Time Machine — reconstruct a freeze_snapshot.py-compatible snapshot for a PAST date.

Spec: experiments/design/03_BACKTEST.md section 3. Output schema matches
freeze_snapshot.py exactly, plus a top-level "meta" honesty marker
({"synthetic_quotes": true, ...}) because historical bid/ask do not exist on our data
plan — spreads come from spread_model.py, mids from historical option bars, IV/greeks
from bisection on pricing.bs_price.

Usage:
  python experiments/rebuild_snapshot.py --date 2026-04-15 --session open
  python experiments/rebuild_snapshot.py --range 2026-02-02:2026-06-30 --sessions open,close
  python experiments/rebuild_snapshot.py --date 2026-07-04 --session close --out-dir <tmp>   (V2 golden test)

Validation gates before trusting output: V1 (discovery), V2 (golden diff) —
see design/04_BACKTEST_TESTS.md.
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import time
import traceback
from datetime import date, datetime, timedelta

import common
import bt_common
import pricing
import spread_model

CHAIN_RANGES = {"short": (1, 3), "medium": (4, 14), "long": (15, 45)}
# As-of times per session. Golden-diff parity runs must override via --cutoff to the
# real snapshot's ts (live sessions rarely freeze at the nominal time — the first
# League Monday froze "open" at 12:30 and close at 15:34).
CUTOFFS = {"open": (9, 31), "close": (15, 50)}
DERIVED_MID_MAX_AGE_DAYS = 5   # oldest prior trade we'll re-price an IV from
CONTRACT_CACHE_DIR = os.path.join(_HERE, "sim", "cache", "contracts")


# ── Alpaca clients (lazy) ────────────────────────────────────────────────────

class Clients:
    def __init__(self):
        from config import Config
        from alpaca.trading.client import TradingClient
        from alpaca.data.historical import (StockHistoricalDataClient,
                                            OptionHistoricalDataClient)
        from alpaca.data.historical.news import NewsClient
        cfg = Config.from_env()
        self.trading = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=True)
        self.stock = StockHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)
        self.option = OptionHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)
        self.news = NewsClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)


def _cutoff_dt(day: date, session: str) -> datetime:
    hm = CUTOFFS[session]
    h, m, s = (hm + (0,))[:3]
    return common.ET.localize(datetime(day.year, day.month, day.day, h, m, s))


# ── Underlying reconstruction (03_BACKTEST.md section 3.1) ───────────────────

def _bar_dict(b) -> dict:
    return {"date": b.timestamp.astimezone(common.ET).strftime("%Y-%m-%d"),
            "open": round(b.open, 2), "high": round(b.high, 2),
            "low": round(b.low, 2), "close": round(b.close, 2), "volume": b.volume}


def fetch_underlying(clients: Clients, symbols: list[str], day: date, session: str,
                     feed: str = "sip") -> dict:
    """Per-symbol as-of view: price, change_pct, daily_bars (4 complete + today
    partial), intraday_bars (last 20 x 5min <= cutoff). One batched call per
    timeframe for ALL symbols. Returns {symbol: {...}} plus '_vixy'.

    feed: 'sip' (default — most accurate, free for historical) or 'iex' (matches
    the live freezer's feed exactly; use for V2 golden-diff parity runs)."""
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
    from alpaca.data.enums import DataFeed

    cutoff = _cutoff_dt(day, session)
    all_syms = sorted(set(symbols) | {"VIXY"})
    data_feed = DataFeed.IEX if feed == "iex" else DataFeed.SIP

    daily = clients.stock.get_stock_bars(StockBarsRequest(
        symbol_or_symbols=all_syms, timeframe=TimeFrame.Day,
        start=(cutoff - timedelta(days=21)).isoformat(),
        end=common.ET.localize(datetime(day.year, day.month, day.day)).isoformat(),
        feed=data_feed,
    )).data

    five_min = clients.stock.get_stock_bars(StockBarsRequest(
        symbol_or_symbols=all_syms, timeframe=TimeFrame(5, TimeFrameUnit.Minute),
        start=(cutoff - timedelta(days=5)).isoformat(), end=cutoff.isoformat(),
        feed=data_feed,
    )).data

    out: dict = {}
    for sym in all_syms:
        prev_days = sorted(daily.get(sym, []), key=lambda b: b.timestamp)
        intraday = [b for b in sorted(five_min.get(sym, []), key=lambda b: b.timestamp)
                    if b.timestamp.astimezone(common.ET) < cutoff]
        today_bars = [b for b in intraday
                      if b.timestamp.astimezone(common.ET).date() == day]
        if not prev_days and not today_bars:
            continue

        if today_bars:
            partial = {"date": day.strftime("%Y-%m-%d"),
                       "open": round(today_bars[0].open, 2),
                       "high": round(max(b.high for b in today_bars), 2),
                       "low": round(min(b.low for b in today_bars), 2),
                       "close": round(today_bars[-1].close, 2),
                       "volume": sum(b.volume for b in today_bars)}
            price = partial["close"]
        else:
            partial = None
            price = round(prev_days[-1].close, 2) if prev_days else None

        prev_close = round(prev_days[-1].close, 2) if prev_days else None
        daily_bars = [_bar_dict(b) for b in prev_days[-(4 if partial else 5):]]
        if partial:
            daily_bars.append(partial)

        out[sym] = {
            "price": price,
            "prev_close": prev_close,
            "change_pct": (round((price - prev_close) / prev_close * 100, 3)
                           if price and prev_close else 0.0),
            "daily_bars": daily_bars,
            "daily_closes_by_date": {b["date"]: b["close"] for b in daily_bars},
            "intraday_bars": [
                {"time": b.timestamp.astimezone(common.ET).strftime("%H:%M"),
                 "open": round(b.open, 2), "high": round(b.high, 2),
                 "low": round(b.low, 2), "close": round(b.close, 2),
                 "volume": b.volume}
                for b in intraday[-20:]],
        }
    return out


# ── News reconstruction (exact replay) ───────────────────────────────────────

def fetch_historical_news(clients: Clients, all_tickers: set[str], day: date,
                          session: str, lookback_hours: int = 12, limit: int = 50):
    from alpaca.data.requests import NewsRequest
    cutoff = _cutoff_dt(day, session)
    req = NewsRequest(
        symbols=",".join(sorted(all_tickers)),
        start=(cutoff - timedelta(hours=lookback_hours)).isoformat(),
        end=cutoff.isoformat(), limit=limit, sort="desc", include_content=False)
    items = []
    for a in clients.news.get_news(req).data.get("news", []):
        items.append({
            "ts": (a.created_at.astimezone(common.ET).strftime("%H:%M ET")
                   if a.created_at else ""),
            "headline": a.headline or "",
            "symbols": a.symbols or [],
        })
    return items


# ── Chain reconstruction (03_BACKTEST.md section 3.2) ────────────────────────

def _cache_path(ticker: str, expiry: date) -> str:
    return os.path.join(CONTRACT_CACHE_DIR, f"{ticker}_{expiry.isoformat()}.json")


def discover_contracts(clients: Clients, ticker: str, expiry: date, spot: float,
                       radius_pct: float, day: date) -> list[dict]:
    """Contract universe for (ticker, expiry) within the strike radius.
    Path A: contracts endpoint (active+inactive). Path B fallback: strike-grid +
    bars probe. Cached per (ticker, expiry) — contracts don't change, only which
    slice of the strike range we need does, so the cache stores everything found
    and we filter by radius at read time."""
    cached = common.load_json(_cache_path(ticker, expiry))
    known: dict[str, dict] = {c["occ"]: c for c in (cached or {}).get("contracts", [])}
    lo, hi = spot * (1 - radius_pct), spot * (1 + radius_pct)

    def _in_radius():
        return [c for c in known.values() if lo <= c["strike"] <= hi]

    if cached is not None and _in_radius():
        return sorted(_in_radius(), key=lambda c: (c["type"], c["strike"]))

    # Path A — contracts endpoint
    from alpaca.trading.requests import GetOptionContractsRequest
    from alpaca.trading.enums import AssetStatus
    for status in (AssetStatus.ACTIVE, AssetStatus.INACTIVE):
        page = None
        while True:
            try:
                resp = clients.trading.get_option_contracts(GetOptionContractsRequest(
                    underlying_symbols=[ticker], status=status,
                    expiration_date=expiry, limit=1000, page_token=page))
            except Exception as e:
                print(f"    {ticker} contracts endpoint ({status}): {type(e).__name__}: {e}")
                break
            for c in (resp.option_contracts or []):
                parsed = common.parse_occ_full(c.symbol)
                if parsed:
                    known[c.symbol] = {"occ": c.symbol, "type": parsed[1],
                                       "strike": parsed[3]}
            page = resp.next_page_token
            if not page:
                break

    # Path B — grid + bars probe, only if A found nothing in radius
    if not _in_radius():
        from alpaca.data.requests import OptionBarsRequest
        from alpaca.data.timeframe import TimeFrame
        candidates = []
        for k in bt_common.strike_grid(spot, radius_pct):
            for t in ("call", "put"):
                occ = bt_common.occ_symbol(ticker, expiry, t, k)
                if occ not in known:
                    candidates.append(occ)
        for i in range(0, len(candidates), 100):
            try:
                data = clients.option.get_option_bars(OptionBarsRequest(
                    symbol_or_symbols=candidates[i:i + 100], timeframe=TimeFrame.Day,
                    start=(day - timedelta(days=10)).isoformat(),
                    end=(day + timedelta(days=1)).isoformat())).data
            except Exception as e:
                print(f"    {ticker} bars probe: {type(e).__name__}: {e}")
                continue
            for occ, bars in (data or {}).items():
                parsed = common.parse_occ_full(occ)
                if bars and parsed:
                    known[occ] = {"occ": occ, "type": parsed[1], "strike": parsed[3]}

    common.save_json(_cache_path(ticker, expiry),
                     {"ticker": ticker, "expiry": expiry.isoformat(),
                      "contracts": sorted(known.values(), key=lambda c: c["occ"])})
    return sorted(_in_radius(), key=lambda c: (c["type"], c["strike"]))


def price_contracts(clients: Clients, contracts: list[dict], ticker: str,
                    expiry: date, day: date, session: str, spot: float,
                    daily_closes_by_date: dict[str, float]) -> dict[str, dict]:
    """mid per OCC: same-day option minute bar <= cutoff, else IV carried forward
    from the most recent prior daily bar (<= DERIVED_MID_MAX_AGE_DAYS old) repriced
    at today's spot/T, else None. Returns {occ: {"mid":, "src":}}."""
    from alpaca.data.requests import OptionBarsRequest
    from alpaca.data.timeframe import TimeFrame

    cutoff = _cutoff_dt(day, session)
    symbols = [c["occ"] for c in contracts]
    marks: dict[str, dict] = {occ: {"mid": None, "src": "none"} for occ in symbols}
    if not symbols:
        return marks

    # Same-day minute bars
    intraday: dict = {}
    for i in range(0, len(symbols), 100):
        try:
            intraday.update(clients.option.get_option_bars(OptionBarsRequest(
                symbol_or_symbols=symbols[i:i + 100], timeframe=TimeFrame.Minute,
                start=common.ET.localize(datetime(day.year, day.month, day.day, 9, 30)).isoformat(),
                end=cutoff.isoformat())).data or {})
        except Exception as e:
            print(f"    {ticker} intraday option bars: {type(e).__name__}: {e}")

    misses = []
    for c in contracts:
        bars = [b for b in intraday.get(c["occ"], [])
                if b.timestamp.astimezone(common.ET) < cutoff]
        if bars:
            marks[c["occ"]] = {"mid": round(sorted(bars, key=lambda b: b.timestamp)[-1].close, 4),
                               "src": "traded"}
        else:
            misses.append(c)

    # Prior-session daily bars -> IV carry-forward reprice
    if misses:
        daily: dict = {}
        miss_syms = [c["occ"] for c in misses]
        for i in range(0, len(miss_syms), 100):
            try:
                daily.update(clients.option.get_option_bars(OptionBarsRequest(
                    symbol_or_symbols=miss_syms[i:i + 100], timeframe=TimeFrame.Day,
                    start=(day - timedelta(days=DERIVED_MID_MAX_AGE_DAYS)).isoformat(),
                    end=common.ET.localize(datetime(day.year, day.month, day.day)).isoformat(),
                )).data or {})
            except Exception as e:
                print(f"    {ticker} daily option bars: {type(e).__name__}: {e}")
        # Carry-forward in TRADING-day time: solving/repricing with calendar T
        # double-decays weekends/holidays the market had already priced out
        # (the July-4 golden pair showed ~10-15% systematically-low mids).
        T_now = bt_common.trading_T(day, expiry)
        for c in misses:
            bars = sorted(daily.get(c["occ"], []), key=lambda b: b.timestamp)
            if not bars:
                continue
            last = bars[-1]
            bar_date = last.timestamp.astimezone(common.ET).date()
            S_then = daily_closes_by_date.get(bar_date.strftime("%Y-%m-%d"))
            if not S_then:
                continue
            T_then = bt_common.trading_T(bar_date, expiry)
            iv_then = bt_common.solve_iv(c["type"], S_then, c["strike"], T_then,
                                         float(last.close))
            if iv_then is None:
                continue
            mid = pricing.bs_price(c["type"], spot, c["strike"], T_now, iv_then)
            marks[c["occ"]] = {"mid": round(mid, 4), "src": "derived"}
    return marks


def build_chain(clients: Clients, model: dict, ticker: str, schedule: str,
                radius_pct: float, chain_name: str, day: date, session: str,
                spot: float, daily_closes_by_date: dict,
                src_counter: dict | None = None) -> dict | None:
    dmin, dmax = CHAIN_RANGES[chain_name]
    expiry = bt_common.expiry_for_date(schedule, dmin, dmax, day)
    dte = (expiry - day).days
    contracts_meta = discover_contracts(clients, ticker, expiry, spot, radius_pct, day)
    if not contracts_meta:
        return None
    marks = price_contracts(clients, contracts_meta, ticker, expiry, day, session,
                            spot, daily_closes_by_date)
    T = max(dte / 365.0, 1e-4)

    # First pass: mids from trades/carry-forward -> calendar-time IV (the League's
    # pricing.py convention, so marks stay consistent downstream)
    solved: dict[str, float] = {}
    for c in contracts_meta:
        mid = marks[c["occ"]]["mid"]
        if mid is not None and mid > 0:
            iv = bt_common.solve_iv(c["type"], spot, c["strike"], T, mid)
            if iv:
                solved[c["occ"]] = iv

    # Second pass: never-traded contracts get a mid modeled from the nearest
    # same-type strike's IV (same trick as pricing.mark_contract) — real chains
    # carry quotes for contracts with zero recent trades, so this closes the
    # membership gap the golden diff exposed.
    for c in contracts_meta:
        if marks[c["occ"]]["mid"] is not None:
            continue
        neighbors = [(abs(o["strike"] - c["strike"]), solved[o["occ"]])
                     for o in contracts_meta
                     if o["type"] == c["type"] and o["occ"] in solved]
        if not neighbors:
            continue
        iv_n = min(neighbors)[1]
        mid = pricing.bs_price(c["type"], spot, c["strike"], T, iv_n)
        if mid > 0.01:
            marks[c["occ"]] = {"mid": round(mid, 4), "src": "modeled"}
            solved[c["occ"]] = iv_n

    if src_counter is not None:
        for m in marks.values():
            src_counter[m["src"]] = src_counter.get(m["src"], 0) + 1

    out = []
    for c in contracts_meta:
        mid = marks[c["occ"]]["mid"]
        if mid is not None and mid > 0:
            iv = solved.get(c["occ"])
            greeks = bt_common.bs_greeks(c["type"], spot, c["strike"], T, iv or 0)
            bid, ask = spread_model.apply(model, ticker, spot, c["strike"], dte, mid)
        else:
            mid, iv = None, None
            greeks = {"delta": None, "gamma": None, "theta": None, "vega": None}
            bid, ask = 0.0, 0.0
        out.append({"occ": c["occ"], "type": c["type"], "strike": c["strike"],
                    "bid": bid, "ask": ask, "mid": mid, "iv": iv,
                    "delta": greeks["delta"], "gamma": greeks["gamma"],
                    "theta": greeks["theta"], "vega": greeks["vega"],
                    "open_interest": None})
    return {"expiration": expiry.isoformat(), "dte": dte, "contracts": out}


# ── Snapshot assembly ────────────────────────────────────────────────────────

def rebuild(clients: Clients, day: date, session: str, out_dir: str,
            model_path: str, throttle: float = 0.0, feed: str = "sip") -> str:
    from universe.config import UNIVERSE
    model = spread_model.load_model(model_path)
    if model["meta"].get("cold_start"):
        print("WARNING: no fitted spread model — using flat 10% fallback "
              "(run spread_model.py fit first)")

    active = [s for s in UNIVERSE if s.enabled]
    date_str = day.strftime("%Y-%m-%d")
    print(f"Rebuilding {len(active)} tickers for {date_str} {session} ...")

    all_news_tickers = {"SPY", "QQQ"}
    for s in active:
        all_news_tickers.add(s.ticker)
        all_news_tickers.update(s.sector_etfs)
        all_news_tickers.update(s.peers)

    underlying = fetch_underlying(clients, [s.ticker for s in active], day, session,
                                  feed=feed)
    try:
        all_news = fetch_historical_news(clients, all_news_tickers, day, session)
    except Exception as e:
        print(f"WARNING: news fetch failed ({type(e).__name__}: {e}) — no news")
        all_news = []

    snapshot = {
        "ts": _cutoff_dt(day, session).isoformat(),
        "date": date_str, "session": session,
        "vixy": underlying.get("VIXY", {}).get("price"),
        "tickers": {},
        "meta": {"synthetic_quotes": True,
                 "rebuilt_at": datetime.now(common.ET).isoformat(),
                 "feed": feed,
                 "spread_model": os.path.basename(model_path),
                 "spread_model_pctile": model["meta"].get("pctile")},
    }

    for sym in active:
        ticker = sym.ticker
        u = underlying.get(ticker)
        if not u or not u.get("price"):
            print(f"  {ticker:<6} NO UNDERLYING DATA — skipped")
            continue
        chains: dict = {}
        src_counter: dict = {}
        wanted = ["medium", "long"] + (["short"] if ticker == "SPY" else [])
        for name in wanted:
            try:
                ch = build_chain(clients, model, ticker, sym.expiry_schedule,
                                 sym.strike_radius_pct, name, day, session,
                                 u["price"], u["daily_closes_by_date"], src_counter)
                if ch:
                    chains[name] = ch
            except Exception as e:
                print(f"  {ticker:<6} chain '{name}' failed: {type(e).__name__}: {e}")
        for src, n in src_counter.items():
            key = f"mid_src_{src}"
            snapshot["meta"][key] = snapshot["meta"].get(key, 0) + n
        relevant = {ticker} | set(sym.sector_etfs) | set(sym.peers) | {"SPY", "QQQ"}
        news = [n for n in all_news
                if not n["symbols"] or any(s in relevant for s in n["symbols"])]
        snapshot["tickers"][ticker] = {
            "price": u["price"], "change_pct": u["change_pct"],
            "daily_bars": u["daily_bars"], "intraday_bars": u["intraday_bars"],
            "chains": chains, "news": news,
        }
        n_contracts = sum(len(c["contracts"]) for c in chains.values())
        n_marked = sum(1 for c in chains.values() for x in c["contracts"]
                       if x["mid"] is not None)
        print(f"  {ticker:<6} price={u['price']:<9} chains={list(chains.keys())} "
              f"contracts={n_contracts} marked={n_marked} news={len(news)}")
        if throttle:
            time.sleep(throttle)

    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{date_str}_{session}.json")
    common.save_json(out_path, snapshot)
    print(f"Snapshot written: {out_path} ({len(snapshot['tickers'])} tickers, "
          f"VIXY={snapshot['vixy']})")
    return out_path


def _date_list(args) -> list[date]:
    if args.date:
        return [common.parse_date(args.date)]
    lo_s, hi_s = args.range.split(":")
    lo, hi = common.parse_date(lo_s), common.parse_date(hi_s)
    out, d = [], lo
    while d <= hi:
        if d.weekday() < 5 and d not in bt_common.MARKET_HOLIDAYS_2026:
            out.append(d)
        d += timedelta(days=1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Rebuild historical market snapshots")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--date", help="single date YYYY-MM-DD")
    g.add_argument("--range", help="inclusive range YYYY-MM-DD:YYYY-MM-DD (weekdays only)")
    ap.add_argument("--session", default=None, choices=["open", "close"])
    ap.add_argument("--sessions", default=None, help="comma list, e.g. open,close")
    ap.add_argument("--out-dir", default=common.SNAPSHOTS_DIR,
                    help="default: LEAGUE_DATA_DIR-aware snapshots dir")
    ap.add_argument("--spread-model", default=spread_model.DEFAULT_MODEL_PATH)
    ap.add_argument("--feed", default="sip", choices=["sip", "iex"],
                    help="stock-bars feed: sip = accurate (default), iex = match "
                         "the live freezer for golden-diff parity")
    ap.add_argument("--cutoff", default=None,
                    help="override the session's as-of time, HH:MM or HH:MM:SS ET "
                         "(golden-diff parity: pass the real snapshot's ts time)")
    ap.add_argument("--skip-existing", action="store_true",
                    help="skip date/session pairs whose output file already exists "
                         "(makes bulk builds resumable)")
    ap.add_argument("--throttle", type=float, default=0.0,
                    help="seconds to sleep between tickers (rate-limit headroom)")
    args = ap.parse_args()

    sessions = ([args.session] if args.session else
                [s.strip() for s in (args.sessions or "open,close").split(",") if s.strip()])
    days = _date_list(args)

    if args.cutoff:
        parts = tuple(int(x) for x in args.cutoff.split(":"))
        for sess in sessions:
            CUTOFFS[sess] = parts
        print(f"cutoff override: {args.cutoff} ET for session(s) {sessions}")

    clients = Clients()
    n_ok = n_fail = n_skip = 0
    for day in days:
        for session in sessions:
            if args.skip_existing and os.path.exists(os.path.join(
                    args.out_dir, f"{day.strftime('%Y-%m-%d')}_{session}.json")):
                n_skip += 1
                continue
            try:
                rebuild(clients, day, session, args.out_dir, args.spread_model,
                        args.throttle, feed=args.feed)
                n_ok += 1
            except Exception as e:
                traceback.print_exc()
                print(f"FAILED {day} {session}: {type(e).__name__}: {e}")
                n_fail += 1
    print(f"\ndone: {n_ok} snapshots ok, {n_fail} failed, {n_skip} skipped (existing)")
    common.log_run("rebuild_snapshot.py", sys.argv[1:], n_fail == 0,
                   f"ok={n_ok} fail={n_fail} skip={n_skip}")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
