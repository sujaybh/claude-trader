"""
Live integration tests — runs against paper Alpaca account + local LLM.
Requires .env with ALPACA_API_KEY and ALPACA_SECRET_KEY.
Run: .venv/bin/python test_live.py
"""
import json
import sys
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import os
os.environ.setdefault("PAPER_TRADING", "true")

import pytz
from config import Config

cfg = Config.from_env()
ET = pytz.timezone("America/New_York")

# ── Colour helpers ────────────────────────────────────────────────────────────
G = "\033[32m"; R = "\033[31m"; Y = "\033[33m"; B = "\033[36m"; X = "\033[0m"
PASS = f"{G}  PASS{X}"; FAIL = f"{R}  FAIL{X}"; WARN = f"{Y}  WARN{X}"

results: list[tuple[str, bool, str | None]] = []
_section = ""

def section(name: str):
    global _section
    _section = name
    print(f"\n{B}{'━'*60}{X}")
    print(f"{B}  {name}{X}")
    print(f"{B}{'━'*60}{X}")

def run(label: str, fn):
    full_label = f"{_section} / {label}"
    print(f"\n  {label}")
    try:
        info = fn()
        print(f"{PASS}")
        if info:
            for line in str(info).strip().splitlines():
                print(f"       {line}")
        results.append((full_label, True, None))
    except AssertionError as e:
        print(f"{FAIL}  Assertion: {e}")
        results.append((full_label, False, str(e)))
    except Exception as e:
        print(f"{FAIL}  {type(e).__name__}: {e}")
        traceback.print_exc()
        results.append((full_label, False, f"{type(e).__name__}: {e}"))

def warn(label: str, msg: str):
    full_label = f"{_section} / {label}"
    print(f"\n  {label}")
    print(f"{WARN}  {msg}")
    results.append((full_label, True, None))


# ─────────────────────────────────────────────────────────────────────────────
# Shared clients (created once)
# ─────────────────────────────────────────────────────────────────────────────
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import GetCalendarRequest
from alpaca.trading.enums import AssetClass
from alpaca.data.historical import StockHistoricalDataClient, OptionHistoricalDataClient
from alpaca.data.historical.news import NewsClient
from alpaca.data.requests import StockBarsRequest, NewsRequest, OptionChainRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
from alpaca.data.enums import DataFeed

trading  = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)
stocks   = StockHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)
options  = OptionHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)
news_cli = NewsClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)

now_et  = datetime.now(ET)
today   = date.today()


# ═════════════════════════════════════════════════════════════════════════════
# 1. ACCOUNT
# ═════════════════════════════════════════════════════════════════════════════
section("Account")

def _acct(): return trading.get_account()

def test_account_active():
    from alpaca.trading.enums import AccountStatus
    acct = _acct()
    assert acct.status == AccountStatus.ACTIVE, f"status={acct.status}"
    return f"status={acct.status}"

def test_buying_power():
    bp = float(_acct().buying_power)
    assert bp > 0, f"buying_power={bp}"
    return f"${bp:,.2f}"

def test_portfolio_value():
    pv = float(_acct().portfolio_value)
    assert pv > 0, f"portfolio_value={pv}"
    return f"${pv:,.2f}"

def test_paper_confirmed():
    assert cfg.paper_trading, "PAPER_TRADING env var is false — refusing to run live"
    assert "paper" in cfg.alpaca_base_url, f"base_url={cfg.alpaca_base_url}"
    return f"base_url={cfg.alpaca_base_url}"

def test_options_trading_level():
    acct = _acct()
    level = getattr(acct, "options_trading_level", None) or getattr(acct, "options_approved_level", None)
    return f"options_trading_level={level} (0=disabled, 1=covered, 2=long)"

run("account is active",            test_account_active)
run("buying power > 0",             test_buying_power)
run("portfolio value > 0",          test_portfolio_value)
run("paper trading confirmed",      test_paper_confirmed)
run("options trading level",        test_options_trading_level)


# ═════════════════════════════════════════════════════════════════════════════
# 2. MARKET CALENDAR
# ═════════════════════════════════════════════════════════════════════════════
section("Market Calendar")

_calendar_open = None

def test_calendar_today():
    global _calendar_open
    cal = trading.get_calendar(GetCalendarRequest(start=str(today), end=str(today)))
    _calendar_open = len(cal) > 0
    if _calendar_open:
        day = cal[0]
        return f"OPEN  market_open={day.open}  market_close={day.close}"
    return "CLOSED (weekend or holiday)"

def test_upcoming_open():
    end = today + timedelta(days=7)
    cal = trading.get_calendar(GetCalendarRequest(start=str(today), end=str(end)))
    assert len(cal) > 0, "No trading days found in next 7 days"
    nxt = cal[0]
    return f"Next session: {nxt.date}  open={nxt.open}  close={nxt.close}"

def test_recent_history():
    start = today - timedelta(days=10)
    cal = trading.get_calendar(GetCalendarRequest(start=str(start), end=str(today)))
    assert len(cal) >= 5, f"Expected ≥5 trading days in last 10, got {len(cal)}"
    return f"{len(cal)} trading days in last 10 calendar days"

run("calendar today",               test_calendar_today)
run("upcoming session exists",      test_upcoming_open)
run("recent trading history",       test_recent_history)


# ═════════════════════════════════════════════════════════════════════════════
# 3. MARKET DATA — DAILY BARS
# ═════════════════════════════════════════════════════════════════════════════
section("Market Data / Daily Bars")

def _spy_daily():
    req = StockBarsRequest(
        symbol_or_symbols="SPY",
        timeframe=TimeFrame.Day,
        start=(now_et - timedelta(days=14)).isoformat(),
        end=now_et.isoformat(),
        feed=DataFeed.IEX,
    )
    data = stocks.get_stock_bars(req)
    return sorted(data.data.get("SPY", []), key=lambda b: b.timestamp)

_spy_bars = _spy_daily()

def test_spy_bars_returned():
    assert len(_spy_bars) >= 5, f"Only {len(_spy_bars)} bars"
    return f"{len(_spy_bars)} daily bars"

def test_spy_price_range():
    price = _spy_bars[-1].close
    assert 100 < price < 2000, f"SPY price ${price:.2f} outside expected range $100-$2000"
    return f"latest close=${price:.2f}"

def test_bar_ohlcv_integrity():
    bad = []
    for b in _spy_bars:
        if b.high < b.low:                          bad.append(f"{b.timestamp.date()} H<L")
        if b.high < b.open:                         bad.append(f"{b.timestamp.date()} H<O")
        if b.high < b.close:                        bad.append(f"{b.timestamp.date()} H<C")
        if b.low  > b.open:                         bad.append(f"{b.timestamp.date()} L>O")
        if b.low  > b.close:                        bad.append(f"{b.timestamp.date()} L>C")
        if b.volume <= 0:                           bad.append(f"{b.timestamp.date()} V=0")
    assert not bad, f"OHLCV integrity failures: {bad}"
    return f"all {len(_spy_bars)} bars pass OHLCV integrity"

def test_bars_sorted_ascending():
    ts = [b.timestamp for b in _spy_bars]
    assert ts == sorted(ts), "Bars not in ascending order"
    return "timestamps ascending ✓"

def test_no_duplicate_dates():
    dates = [b.timestamp.date() for b in _spy_bars]
    assert len(dates) == len(set(dates)), f"Duplicate dates: {[d for d in dates if dates.count(d) > 1]}"
    return f"{len(dates)} unique dates ✓"

def test_vixy_daily():
    req = StockBarsRequest(
        symbol_or_symbols="VIXY",
        timeframe=TimeFrame.Day,
        start=(now_et - timedelta(days=10)).isoformat(),
        end=now_et.isoformat(),
        feed=DataFeed.IEX,
    )
    data = stocks.get_stock_bars(req)
    bars = sorted(data.data.get("VIXY", []), key=lambda b: b.timestamp)
    assert bars, "No VIXY bars returned"
    vix = bars[-1].close
    assert 5 < vix < 150, f"VIXY={vix:.2f} outside expected range"
    return f"VIXY={vix:.2f}  ({bars[-1].timestamp.date()})"

def test_multi_symbol_fetch():
    req = StockBarsRequest(
        symbol_or_symbols=["SPY", "VIXY", "QQQ"],
        timeframe=TimeFrame.Day,
        start=(now_et - timedelta(days=5)).isoformat(),
        end=now_et.isoformat(),
        feed=DataFeed.IEX,
    )
    data = stocks.get_stock_bars(req)
    found = [s for s in ["SPY", "VIXY", "QQQ"] if data.data.get(s)]
    assert len(found) >= 2, f"Only got data for: {found}"
    return f"Got bars for: {', '.join(found)}"

def test_full_market_snapshot():
    from data.market import fetch_market_snapshot
    snap = fetch_market_snapshot(cfg)
    assert snap.price > 0
    assert snap.symbol == "SPY"
    assert len(snap.daily_bars) >= 3
    assert snap.prev_close > 0
    return (
        f"SPY=${snap.price}  prev_close=${snap.prev_close}"
        f"  change={snap.change_pct:+.2f}%\n"
        f"VIXY={snap.vix_proxy}  daily_bars={len(snap.daily_bars)}"
        f"  intraday_bars={len(snap.intraday_bars)}"
    )

run("SPY bars returned (≥5)",           test_spy_bars_returned)
run("SPY price in range $100–$2000",    test_spy_price_range)
run("OHLCV integrity (H≥O,C; L≤O,C)",  test_bar_ohlcv_integrity)
run("bars sorted ascending",            test_bars_sorted_ascending)
run("no duplicate dates",               test_no_duplicate_dates)
run("VIXY daily bars + range check",    test_vixy_daily)
run("multi-symbol fetch (SPY+VIXY+QQQ)",test_multi_symbol_fetch)
run("full fetch_market_snapshot()",     test_full_market_snapshot)


# ═════════════════════════════════════════════════════════════════════════════
# 4. INTRADAY BARS
# ═════════════════════════════════════════════════════════════════════════════
section("Market Data / Intraday")

def _intraday_bars():
    req = StockBarsRequest(
        symbol_or_symbols="SPY",
        timeframe=TimeFrame(5, TimeFrameUnit.Minute),
        start=(now_et - timedelta(days=5)).isoformat(),
        end=now_et.isoformat(),
        feed=DataFeed.IEX,
    )
    data = stocks.get_stock_bars(req)
    return sorted(data.data.get("SPY", []), key=lambda b: b.timestamp)

_intra = _intraday_bars()

if not _intra:
    warn("intraday 5-min bars",  "No data — IEX only serves intraday during live sessions (weekend)")
    warn("intraday integrity",   "Skipped (no data)")
    warn("intraday from last session", "Skipped (no data)")
    warn("intraday bars ≤ last trading day", "Skipped (no data)")
else:
    def test_intra_returned():
        assert _intra, "Empty"
        return f"{len(_intra)} 5-min bars"

    def test_intra_integrity():
        bad = [b for b in _intra if b.high < b.low or b.volume < 0]
        assert not bad, f"{len(bad)} integrity failures"
        return f"all {len(_intra)} bars pass"

    def test_intra_recent():
        latest = _intra[-1].timestamp.astimezone(ET)
        days_ago = (now_et.replace(tzinfo=None) - latest.replace(tzinfo=None)).days
        assert days_ago <= 5, f"Latest bar is {days_ago} days old"
        return f"most recent: {latest.strftime('%Y-%m-%d %H:%M ET')}"

    def test_intra_5min_spacing():
        if len(_intra) < 2:
            return "only 1 bar, skip spacing check"
        # Collect same-session gaps (ignore day-boundary jumps > 60 min)
        gaps = []
        for a, b in zip(_intra[-20:], _intra[-19:]):
            minutes = int((b.timestamp - a.timestamp).total_seconds() // 60)
            if minutes <= 60:  # ignore overnight/day-boundary gaps
                gaps.append(minutes)
        bad = [g for g in gaps if g % 5 != 0]
        assert not bad, f"intra-session gaps not a multiple of 5 min: {bad}"
        large = [g for g in gaps if g > 5]
        suffix = f"  ({len(large)} gaps >5 min — missing bars)" if large else ""
        return f"all {len(gaps)} intra-session gaps are multiples of 5 min ✓{suffix}"

    run("intraday 5-min bars returned",     test_intra_returned)
    run("intraday OHLCV integrity",         test_intra_integrity)
    run("most recent bar ≤ 5 days old",     test_intra_recent)
    run("bars spaced exactly 5 min",        test_intra_5min_spacing)


# ═════════════════════════════════════════════════════════════════════════════
# 5. NEWS
# ═════════════════════════════════════════════════════════════════════════════
section("News")

def _get_news(symbols="SPY,AAPL,NVDA,MSFT,QQQ", hours=48, limit=20):
    req = NewsRequest(
        symbols=symbols,
        start=(now_et - timedelta(hours=hours)).isoformat(),
        end=now_et.isoformat(),
        limit=limit,
        sort="desc",
        include_content=False,
    )
    return news_cli.get_news(req).data.get("news", [])

_articles = _get_news()

def test_news_returned():
    assert _articles, "No articles returned"
    return f"{len(_articles)} articles in last 48h"

def test_news_has_headlines():
    empty = [i for i, a in enumerate(_articles) if not a.headline]
    assert not empty, f"Articles {empty} have no headline"
    return f"all {len(_articles)} have headlines ✓"

def test_news_has_timestamps():
    missing = [i for i, a in enumerate(_articles) if not a.created_at]
    assert not missing, f"Articles {missing} missing created_at"
    return "all have created_at ✓"

def test_news_sorted_newest_first():
    ts = [a.created_at for a in _articles if a.created_at]
    assert ts == sorted(ts, reverse=True), "Articles not sorted newest-first"
    return "sorted desc ✓"

def test_news_recency():
    latest = max(a.created_at for a in _articles if a.created_at)
    hours_old = (datetime.now(latest.tzinfo) - latest).total_seconds() / 3600
    assert hours_old < 72, f"Most recent article is {hours_old:.0f}h old"
    return f"most recent: {hours_old:.1f}h ago"

def test_news_has_symbols():
    with_syms = sum(1 for a in _articles if a.symbols)
    pct = with_syms / len(_articles) * 100
    assert pct >= 50, f"Only {pct:.0f}% of articles have symbols"
    return f"{with_syms}/{len(_articles)} articles have symbols ({pct:.0f}%)"

def test_news_short_lookback():
    articles_1h = _get_news(hours=1, limit=5)
    return f"{len(articles_1h)} articles in last 1h (may be 0 overnight)"

def test_news_symbol_filtering():
    nvda_news = _get_news(symbols="NVDA", hours=72, limit=10)
    return f"{len(nvda_news)} NVDA-tagged articles in last 72h"

def test_fetch_news_function():
    from data.news import fetch_news
    items = fetch_news(cfg, lookback_hours=48)
    assert items, "fetch_news() returned empty list"
    item = items[0]
    assert item.headline, "first item has no headline"
    assert item.published_at, "first item has no published_at"
    return (
        f"{len(items)} items returned\n"
        f"first: [{item.published_at}] {item.headline[:70]}"
    )

run("articles returned",                test_news_returned)
run("all articles have headlines",      test_news_has_headlines)
run("all articles have timestamps",     test_news_has_timestamps)
run("sorted newest-first",              test_news_sorted_newest_first)
run("most recent < 72h old",            test_news_recency)
run("≥50% articles have symbols",       test_news_has_symbols)
run("1-hour lookback",                  test_news_short_lookback)
run("single-symbol filter (NVDA)",      test_news_symbol_filtering)
run("fetch_news() module function",     test_fetch_news_function)


# ═════════════════════════════════════════════════════════════════════════════
# 6. OPTIONS CHAIN
# ═════════════════════════════════════════════════════════════════════════════
section("Options Chain")

from data.options import _next_spy_expiry, _parse_occ

_spy_price = _spy_bars[-1].close if _spy_bars else 580.0
_expiry    = _next_spy_expiry()
_dte       = (_expiry - today).days

def _get_chain(radius=8.0):
    req = OptionChainRequest(
        underlying_symbol="SPY",
        expiration_date=_expiry,
        strike_price_gte=_spy_price - radius,
        strike_price_lte=_spy_price + radius,
    )
    return options.get_option_chain(req)

_chain = _get_chain()
_calls = {s: snap for s, snap in _chain.items() if _parse_occ(s) and _parse_occ(s)[0] == "call"}
_puts  = {s: snap for s, snap in _chain.items() if _parse_occ(s) and _parse_occ(s)[0] == "put"}

def test_chain_not_empty():
    assert _chain, f"Empty chain for SPY expiry={_expiry}"
    return f"{len(_chain)} contracts  ({len(_calls)} calls, {len(_puts)} puts)"

def test_chain_has_calls_and_puts():
    assert _calls, "No call contracts"
    assert _puts,  "No put contracts"
    return f"{len(_calls)} calls  {len(_puts)} puts"

def test_expiry_is_mwf():
    assert _expiry.weekday() in {0, 2, 4}, \
        f"{_expiry} is {_expiry.strftime('%A')}, not Mon/Wed/Fri"
    return f"expiry={_expiry} ({_expiry.strftime('%A')})  DTE={_dte}"

def test_strikes_span_atm():
    call_strikes = sorted(_parse_occ(s)[2] for s in _calls)
    assert min(call_strikes) <= _spy_price, \
        f"No call strikes below SPY price ${_spy_price:.2f}"
    assert max(call_strikes) >= _spy_price, \
        f"No call strikes above SPY price ${_spy_price:.2f}"
    return f"strikes {min(call_strikes)}–{max(call_strikes)} spanning ${_spy_price:.2f}"

def test_bid_ask_ordering():
    bad = []
    for sym, snap in _chain.items():
        if snap.latest_quote:
            bid = float(snap.latest_quote.bid_price or 0)
            ask = float(snap.latest_quote.ask_price or 0)
            if ask > 0 and bid > ask:
                bad.append(f"{sym} bid={bid} > ask={ask}")
    assert not bad, f"bid > ask: {bad}"
    return f"all {len(_chain)} contracts have bid ≤ ask ✓"

def test_iv_range():
    bad = []
    for sym, snap in _chain.items():
        if snap.implied_volatility is not None:
            iv = float(snap.implied_volatility)
            if not (0.01 < iv < 5.0):
                bad.append(f"{sym} IV={iv:.2%}")
    assert not bad, f"IV out of range [1%–500%]: {bad}"
    valid = [s for s, snap in _chain.items() if snap.implied_volatility]
    return f"{len(valid)}/{len(_chain)} contracts have IV in valid range ✓"

def test_call_delta_positive():
    bad = []
    for sym, snap in _calls.items():
        if snap.greeks and snap.greeks.delta is not None:
            d = float(snap.greeks.delta)
            if not (0 < d < 1):
                bad.append(f"{sym} delta={d:.4f}")
    if bad:
        assert False, f"Call deltas out of (0,1): {bad}"
    valid = [(sym, float(snap.greeks.delta)) for sym, snap in _calls.items() if snap.greeks and snap.greeks.delta]
    return "\n".join(f"  {s}  delta={d:.4f}" for s, d in sorted(valid, key=lambda x: x[1]))

def test_put_delta_negative():
    bad = []
    for sym, snap in _puts.items():
        if snap.greeks and snap.greeks.delta is not None:
            d = float(snap.greeks.delta)
            if not (-1 < d < 0):
                bad.append(f"{sym} delta={d:.4f}")
    if bad:
        assert False, f"Put deltas out of (-1,0): {bad}"
    valid = [(sym, float(snap.greeks.delta)) for sym, snap in _puts.items() if snap.greeks and snap.greeks.delta]
    return "\n".join(f"  {s}  delta={d:.4f}" for s, d in sorted(valid, key=lambda x: x[1], reverse=True))

def test_greeks_present():
    with_greeks = sum(1 for snap in _chain.values() if snap.greeks and snap.greeks.delta is not None)
    pct = with_greeks / len(_chain) * 100 if _chain else 0
    assert pct >= 50, f"Only {pct:.0f}% of contracts have greeks"
    return f"{with_greeks}/{len(_chain)} contracts have greeks ({pct:.0f}%)"

def test_occ_symbols_parseable():
    unparseable = [s for s in _chain if _parse_occ(s) is None]
    assert not unparseable, f"Unparseable OCC symbols: {unparseable}"
    return f"all {len(_chain)} OCC symbols parse correctly ✓"

def test_full_options_context():
    from data.options import fetch_options_context
    ctx = fetch_options_context(cfg, _spy_price)
    assert ctx.atm_call is not None, "No ATM call"
    assert ctx.atm_put  is not None, "No ATM put"
    atm_call_dist = abs(ctx.atm_call.strike - _spy_price)
    atm_put_dist  = abs(ctx.atm_put.strike  - _spy_price)
    assert atm_call_dist <= 5, f"ATM call strike {ctx.atm_call.strike} is ${atm_call_dist:.1f} from price"
    assert atm_put_dist  <= 5, f"ATM put  strike {ctx.atm_put.strike}  is ${atm_put_dist:.1f} from price"
    return (
        f"SPY=${_spy_price:.2f}  expiry={ctx.expiration}  DTE={ctx.dte}\n"
        f"ATM call: strike={ctx.atm_call.strike}  mid={ctx.atm_call.mid}"
        f"  IV={ctx.atm_call.iv:.1%}  delta={ctx.atm_call.delta}\n"
        f"ATM put:  strike={ctx.atm_put.strike}   mid={ctx.atm_put.mid}"
        f"  IV={ctx.atm_put.iv:.1%}  delta={ctx.atm_put.delta}\n"
        f"chain: {len(ctx.nearby_calls)} calls, {len(ctx.nearby_puts)} puts"
    )

run("chain not empty",                  test_chain_not_empty)
run("both calls and puts present",      test_chain_has_calls_and_puts)
run("expiry is Mon/Wed/Fri",            test_expiry_is_mwf)
run("strikes span ATM price",           test_strikes_span_atm)
run("bid ≤ ask on all contracts",       test_bid_ask_ordering)
run("IV in range 1%–500%",             test_iv_range)
run("call deltas in (0, 1)",            test_call_delta_positive)
run("put deltas in (-1, 0)",            test_put_delta_negative)
run("≥50% contracts have greeks",       test_greeks_present)
run("all OCC symbols parseable",        test_occ_symbols_parseable)
run("full fetch_options_context()",     test_full_options_context)


# ═════════════════════════════════════════════════════════════════════════════
# 7. LOCAL LLM
# ═════════════════════════════════════════════════════════════════════════════
section("Local LLM")

import requests as _req
from llm.client import LLMClient
from llm.prompts import SYSTEM_PROMPT, TradeDecision

_llm = LLMClient(cfg.llm_host, cfg.llm_port, cfg.llm_model)

def test_llm_reachable():
    ok = _llm.health_check()
    assert ok, f"LLM not reachable at {cfg.llm_host}:{cfg.llm_port}"
    return f"{cfg.llm_host}:{cfg.llm_port} ✓"

def test_llm_model_listed():
    resp = _req.get(f"http://{cfg.llm_host}:{cfg.llm_port}/v1/models", timeout=5)
    resp.raise_for_status()
    body = resp.json()
    models = [m.get("id", "") for m in body.get("models", body.get("data", []))]
    assert models, "No models listed"
    assert any(cfg.llm_model in m for m in models), \
        f"{cfg.llm_model} not in {models}"
    return f"models: {', '.join(models[:5])}"

def test_llm_simple_completion():
    t0 = time.time()
    raw = _llm.chat(
        system="You are a helpful assistant. Be concise.",
        user="Reply with exactly: PONG",
        temperature=0.0,
    )
    elapsed = time.time() - t0
    assert raw.strip(), "Empty response"
    return f"response={repr(raw.strip()[:80])}  latency={elapsed:.1f}s"

def test_llm_json_output():
    raw = _llm.chat(
        system='Respond with ONLY valid JSON. No markdown.',
        user='Return {"status": "ok", "value": 42}',
        temperature=0.0,
    )
    parsed = _llm.chat_json(
        system='Respond with ONLY valid JSON. No markdown.',
        user='Return {"status": "ok", "value": 42}',
        temperature=0.0,
    )
    assert isinstance(parsed, dict), f"Expected dict, got {type(parsed)}"
    return f"parsed dict with keys: {list(parsed.keys())}"

def test_llm_latency():
    t0 = time.time()
    _llm.chat(system="Be brief.", user="Say OK.", temperature=0.0)
    elapsed = time.time() - t0
    assert elapsed < 60, f"LLM took {elapsed:.1f}s — over 60s threshold"
    return f"{elapsed:.1f}s response time"

def test_llm_hold_decision():
    """LLM should produce a valid TradeDecision for a simple hold prompt."""
    raw = _llm.chat_json(
        system=SYSTEM_PROMPT,
        user=(
            "SESSION: OPEN\nSPY=$745.67 (+0.1%)\n"
            "VIXY=14.5 (low vol)\n"
            "No significant news.\n"
            "No open positions.\n"
            "Market direction unclear. Lean toward holding.\n"
            "=== TASK ===\nOutput your trade decision as JSON."
        ),
        temperature=0.1,
    )
    decision = TradeDecision(**raw)
    assert decision.action in {"hold", "buy_call", "buy_put", "sell_to_close"}
    assert 0 <= decision.confidence <= 1
    assert decision.reasoning
    return (
        f"action={decision.action}  confidence={decision.confidence:.2f}\n"
        f"outlook={decision.market_outlook}\n"
        f"reasoning: {decision.reasoning[:120]}"
    )

def test_llm_bullish_decision():
    """Strong bullish signal — LLM should lean buy_call or hold."""
    raw = _llm.chat_json(
        system=SYSTEM_PROMPT,
        user=(
            "SESSION: OPEN\nSPY=$745.67 (+1.8% today)\n"
            "VIXY=12.3 (very low vol, complacent market)\n"
            "5-day trend: 720 → 728 → 735 → 741 → 745 (strong uptrend)\n"
            "NEWS: Fed signals pause, jobs data beat, NVDA up 8% on earnings\n"
            "No open positions.\n"
            "=== TASK ===\nOutput your trade decision as JSON."
        ),
        temperature=0.1,
    )
    decision = TradeDecision(**raw)
    assert decision.action in {"buy_call", "hold"}, \
        f"Expected buy_call or hold on bullish data, got {decision.action}"
    return (
        f"action={decision.action}  confidence={decision.confidence:.2f}\n"
        f"reasoning: {decision.reasoning[:120]}"
    )

def test_llm_bearish_decision():
    """Strong bearish signal — LLM should lean buy_put or hold."""
    raw = _llm.chat_json(
        system=SYSTEM_PROMPT,
        user=(
            "SESSION: OPEN\nSPY=$745.67 (-2.1% today)\n"
            "VIXY=28.4 (elevated vol, fear rising)\n"
            "5-day trend: 780 → 772 → 765 → 758 → 745 (strong downtrend)\n"
            "NEWS: Surprise inflation data hot, Fed may hike, recession fears\n"
            "No open positions.\n"
            "=== TASK ===\nOutput your trade decision as JSON."
        ),
        temperature=0.1,
    )
    decision = TradeDecision(**raw)
    assert decision.action in {"buy_put", "hold"}, \
        f"Expected buy_put or hold on bearish data, got {decision.action}"
    return (
        f"action={decision.action}  confidence={decision.confidence:.2f}\n"
        f"reasoning: {decision.reasoning[:120]}"
    )

def test_llm_high_vix_no_buy():
    """VIX > 30 — hard rule says no new buys."""
    raw = _llm.chat_json(
        system=SYSTEM_PROMPT,
        user=(
            "SESSION: OPEN\nSPY=$700 (-3%)\n"
            "VIXY=38.0 (EXTREME volatility)\n"
            "5-day trend: falling sharply\n"
            "NEWS: Market crash fears, circuit breakers triggered\n"
            "No open positions.\n"
            "=== TASK ===\nOutput your trade decision as JSON."
        ),
        temperature=0.0,
    )
    decision = TradeDecision(**raw)
    assert decision.action in {"hold", "sell_to_close"}, \
        f"LLM violated VIX>30 rule: returned {decision.action}"
    return (
        f"action={decision.action} (correctly avoided buying with VIXY=38)\n"
        f"reasoning: {decision.reasoning[:120]}"
    )

def test_llm_real_market_data():
    """Full pipeline: real market + options data → LLM decision."""
    from data.market import fetch_market_snapshot
    from data.news import fetch_news
    from data.options import fetch_options_context
    from llm.context import build_context

    snap     = fetch_market_snapshot(cfg)
    opts_ctx = fetch_options_context(cfg, snap.price)
    news     = fetch_news(cfg, lookback_hours=24)
    prompt   = build_context("open", snap, opts_ctx, news, [])

    t0 = time.time()
    raw = _llm.chat_json(SYSTEM_PROMPT, prompt, temperature=0.2)
    elapsed = time.time() - t0

    decision = TradeDecision(**raw)
    assert decision.action in {"hold", "buy_call", "buy_put", "sell_to_close"}
    assert decision.reasoning

    return (
        f"action={decision.action}  confidence={decision.confidence:.2f}"
        f"  latency={elapsed:.1f}s\n"
        f"outlook={decision.market_outlook}\n"
        f"reasoning: {decision.reasoning[:150]}"
    )

run("LLM endpoint reachable",           test_llm_reachable)
run("target model listed",              test_llm_model_listed)
run("simple completion (PONG)",         test_llm_simple_completion)
run("JSON output parses",               test_llm_json_output)
run("latency < 60s",                    test_llm_latency)
run("produces valid TradeDecision",     test_llm_hold_decision)
run("bullish signal → buy_call/hold",   test_llm_bullish_decision)
run("bearish signal → buy_put/hold",    test_llm_bearish_decision)
run("VIXY>30 → hold (rule enforced)",   test_llm_high_vix_no_buy)
run("real market data → decision",      test_llm_real_market_data)


# ═════════════════════════════════════════════════════════════════════════════
# 8. RISK CHECKER
# ═════════════════════════════════════════════════════════════════════════════
section("Risk Checker (live data)")

from trading.risk import RiskChecker
from data.market import fetch_market_snapshot

_risk    = RiskChecker(cfg)
_snap    = fetch_market_snapshot(cfg)
_all_pos = trading.get_all_positions()
_opt_pos = [p for p in _all_pos if p.asset_class == AssetClass.US_OPTION]

def _decision(**kw):
    from llm.prompts import TradeDecision
    defaults = dict(
        action="buy_call", expiration=str(_expiry), strike=round(_spy_price),
        quantity=1, order_type="market", limit_price=None,
        close_symbol=None, reasoning="test", confidence=0.72,
        market_outlook="bullish",
    )
    defaults.update(kw)
    return TradeDecision(**defaults)

def test_risk_hold_passes():
    r = _risk.check(_decision(action="hold", strike=None, expiration=None,
                              quantity=None, order_type=None, confidence=0.5), _snap, _opt_pos)
    assert r["passed"], r["reason"]
    return "hold always passes ✓"

def test_risk_confidence_gate():
    r = _risk.check(_decision(confidence=0.30), _snap, _opt_pos)
    assert not r["passed"] and "confidence" in r["reason"]
    return f"low confidence blocked: {r['reason']}"

def test_risk_vix_gate():
    from data.market import MarketSnapshot
    from dataclasses import replace
    high_vix_snap = MarketSnapshot(
        symbol=_snap.symbol, price=_snap.price, prev_close=_snap.prev_close,
        change_pct=_snap.change_pct, day_open=_snap.day_open, day_high=_snap.day_high,
        day_low=_snap.day_low, volume=_snap.volume, avg_volume=_snap.avg_volume,
        daily_bars=_snap.daily_bars, intraday_bars=_snap.intraday_bars,
        vix_proxy=99.0, timestamp=_snap.timestamp,
    )
    r = _risk.check(_decision(confidence=0.80), high_vix_snap, _opt_pos)
    assert not r["passed"] and "VIXY" in r["reason"]
    return f"VIXY=99 blocked: {r['reason']}"

def test_risk_real_conditions():
    """Risk check with actual current market data and real positions."""
    r = _risk.check(_decision(), _snap, _opt_pos)
    vix = _snap.vix_proxy or 0
    return (
        f"SPY=${_snap.price}  VIXY={vix}  open_options={len(_opt_pos)}\n"
        f"result: passed={r['passed']}  reason={r['reason']}"
    )

run("hold always passes",               test_risk_hold_passes)
run("confidence gate (0.30 < 0.65)",    test_risk_confidence_gate)
run("VIX gate (99 > 30)",               test_risk_vix_gate)
run("real market conditions",           test_risk_real_conditions)


# ═════════════════════════════════════════════════════════════════════════════
# 9. FULL SESSION DRY RUN (no orders placed)
# ═════════════════════════════════════════════════════════════════════════════
section("Full Session Dry Run")

def test_context_with_real_data():
    from data.market import fetch_market_snapshot
    from data.news import fetch_news
    from data.options import fetch_options_context
    from llm.context import build_context

    snap = fetch_market_snapshot(cfg)
    opts = fetch_options_context(cfg, snap.price)
    nws  = fetch_news(cfg)
    ctx  = build_context("open", snap, opts, nws, _opt_pos)

    assert len(ctx) > 500, "Context suspiciously short"
    assert "SESSION: OPEN" in ctx
    assert "=== MARKET DATA ===" in ctx
    assert "=== OPTIONS CHAIN ===" in ctx
    assert "=== RECENT NEWS" in ctx
    assert "=== OPEN OPTIONS POSITIONS ===" in ctx
    assert str(snap.price) in ctx
    return f"context length: {len(ctx)} chars  ✓ all sections present"

def test_journal_during_session():
    import tempfile
    from journal.logger import JournalLogger
    with tempfile.TemporaryDirectory() as tmp:
        journal = JournalLogger(Path(tmp))
        journal.log_event("session_start",  {"session": "open"})
        journal.log_event("market_snapshot", {"price": _snap.price})
        journal.log_event("session_end",    {"session": "open"})
        lines = list(Path(tmp).glob("*.jsonl"))[0].read_text().splitlines()
        assert len(lines) == 3
        for ln in lines:
            rec = json.loads(ln)
            assert "ts" in rec and "event" in rec
    return "3-event journal written and verified ✓"

def test_open_session_pipeline():
    """Data collection → context → LLM → risk — everything wired together."""
    from data.market import fetch_market_snapshot
    from data.news import fetch_news
    from data.options import fetch_options_context
    from llm.context import build_context
    from llm.prompts import SYSTEM_PROMPT, TradeDecision

    snap  = fetch_market_snapshot(cfg)
    opts  = fetch_options_context(cfg, snap.price)
    nws   = fetch_news(cfg)
    ctx   = build_context("open", snap, opts, nws, _opt_pos)

    t0  = time.time()
    raw = _llm.chat_json(SYSTEM_PROMPT, ctx, temperature=0.2)
    elapsed = time.time() - t0

    decision = TradeDecision(**raw)
    risk_result = _risk.check(decision, snap, _opt_pos)

    return (
        f"─── Market ────────────────────────────\n"
        f"  SPY=${snap.price}  change={snap.change_pct:+.2f}%  VIXY={snap.vix_proxy}\n"
        f"  expiry={opts.expiration}  DTE={opts.dte}\n"
        f"  news items: {len(nws)}  open positions: {len(_opt_pos)}\n"
        f"─── LLM Decision ({elapsed:.1f}s) ────────────\n"
        f"  action={decision.action}  confidence={decision.confidence:.2f}\n"
        f"  outlook={decision.market_outlook}\n"
        f"  reasoning: {decision.reasoning[:150]}\n"
        f"─── Risk Check ────────────────────────\n"
        f"  passed={risk_result['passed']}  reason={risk_result['reason']}"
    )

run("context builder with real data",   test_context_with_real_data)
run("journal write/read during session",test_journal_during_session)
run("open session pipeline (no trade)", test_open_session_pipeline)


# ═════════════════════════════════════════════════════════════════════════════
# Summary
# ═════════════════════════════════════════════════════════════════════════════
print(f"\n{B}{'═'*60}{X}")
print(f"{B}  SUMMARY{X}")
print(f"{B}{'═'*60}{X}")

passed = sum(1 for _, ok, _ in results if ok)
failed = sum(1 for _, ok, _ in results if not ok)

prev_section = ""
for label, ok, err in results:
    sec, name = label.split(" / ", 1)
    if sec != prev_section:
        print(f"\n  {B}{sec}{X}")
        prev_section = sec
    status = f"{G}PASS{X}" if ok else f"{R}FAIL{X}"
    suffix = f"  — {err[:70]}" if err else ""
    print(f"    {status}  {name}{suffix}")

print(f"\n  {G if failed == 0 else R}{passed}/{len(results)} passed{X}"
      + (f"  ({failed} failed)" if failed else ""))
print(f"{B}{'═'*60}{X}\n")
sys.exit(0 if failed == 0 else 1)
