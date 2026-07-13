"""Midday monitoring: fetch live P&L for all open positions + recent news.

Run at 12:30 PM ET.  No orders placed — read-only.

Usage:
    python step_midday.py
"""
import pytz
from datetime import datetime

from config import Config
from data.market import fetch_market_snapshot
from data.news import fetch_news
from state.portfolio import PortfolioState, STATE_FILE, reconcile_state
from trading.positions import fetch_live_prices, get_options_positions
from alpaca.trading.client import TradingClient
from journal.logger import JournalLogger
from universe.config import UNIVERSE

ET = pytz.timezone('America/New_York')
now_et = datetime.now(ET)
print(f'Midday check — {now_et.strftime("%Y-%m-%d %H:%M")} ET')
print()

cfg = Config.from_env()
trading_client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)
journal = JournalLogger()
state = PortfolioState.load(STATE_FILE)

# Sync state before reading positions
reconcile_state(state, trading_client, journal)
state.save(STATE_FILE)

live_prices = fetch_live_prices(trading_client)

if not state.positions:
    print('No open positions. Nothing to monitor.')
    raise SystemExit(0)

# Build universe lookup for news
active = [s for s in UNIVERSE if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)]
symbol_cfg_map = {s.ticker: s for s in active}

# Fetch news for all underlying tickers
underlyings = {p.symbol for p in state.positions}
all_news_tickers = {'SPY', 'QQQ'} | underlyings
for sym in underlyings:
    sc = symbol_cfg_map.get(sym)
    if sc:
        all_news_tickers.update(sc.sector_etfs)
        all_news_tickers.update(sc.peers)
all_news = fetch_news(cfg, symbols=sorted(all_news_tickers), limit=30)

print('=' * 70)
print('OPEN POSITIONS — LIVE P&L')
print('=' * 70)

stops = []
gains = []
for pos in state.positions:
    live = live_prices.get(pos.occ_symbol)
    if live:
        cur, unreal_pl, unreal_pct = live
        flag = ''
        if unreal_pct < -0.30:
            flag = '  *** STOP-LOSS ***'
            stops.append(pos)
        elif unreal_pct > 0.40:
            flag = '  *** LOCK PROFIT? ***'
            gains.append(pos)
        print(f'  [{pos.symbol}/{pos.strategy}]  {pos.occ_symbol}')
        print(f'    entry=${pos.entry_price:.2f}  current=${cur:.2f}  unrealized=${unreal_pl:+.0f} ({unreal_pct:+.1%}){flag}')
        print(f'    opened={pos.opened_at[:10]}  expires={pos.target_exit_date}')
        print(f'    reason: {pos.reasoning[:100]}')
    else:
        print(f'  [{pos.symbol}/{pos.strategy}]  {pos.occ_symbol}')
        print(f'    (no live price — may be illiquid or expired)')
    print()

print('=' * 70)
print('RECENT NEWS (last 12h)')
print('=' * 70)
recent_cutoff = now_et.replace(hour=now_et.hour - 12 if now_et.hour >= 12 else 0, minute=0, second=0)
for n in all_news[:20]:
    print(f'  [{", ".join(n.symbols or ["?"])}]  {n.headline}')
print()

print('=' * 70)
print('SUMMARY')
print('=' * 70)
if stops:
    print(f'  STOP-LOSS candidates ({len(stops)}):')
    for p in stops:
        lv = live_prices.get(p.occ_symbol)
        pct = f'{lv[2]:+.1%}' if lv else 'N/A'
        print(f'    {p.occ_symbol}  {pct}  — consider sell_to_close now')
if gains:
    print(f'  LOCK-PROFIT candidates ({len(gains)}):')
    for p in gains:
        lv = live_prices.get(p.occ_symbol)
        pct = f'{lv[2]:+.1%}' if lv else 'N/A'
        print(f'    {p.occ_symbol}  {pct}  — consider sell_to_close or hold to close session')

if not stops and not gains:
    print('  No urgent action needed. All positions within normal range.')
print()
print('If exits are needed: edit DECISIONS in step3_midday.py and run it.')
print(f'Journal: {journal.path}')
