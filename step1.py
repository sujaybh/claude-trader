"""Step 1: Fetch market data and build contexts for all active symbols.

Usage:
    python step1.py          # open session (default)
    python step1.py close    # close session (3:50 PM ET)
"""
import sys
import pytz
from datetime import datetime

SESSION = sys.argv[1] if len(sys.argv) > 1 else 'open'

ET = pytz.timezone('America/New_York')
now_et = datetime.now(ET)

# Warn if running a close session after market close or before 3:45 PM
if SESSION == 'close':
    if now_et.hour > 16 or (now_et.hour == 16 and now_et.minute > 5):
        print(f'WARNING: It is {now_et.strftime("%H:%M")} ET — market is CLOSED. Orders will fail.')
        print('Run this session before 4:00 PM ET. Proceeding for logging purposes only.')
        print()
    elif now_et.hour < 15 or (now_et.hour == 15 and now_et.minute < 45):
        print(f'WARNING: It is {now_et.strftime("%H:%M")} ET — too early for a close session (target: 3:50 PM ET).')
        print()

if SESSION == 'open':
    if now_et.hour > 10 or (now_et.hour == 10 and now_et.minute > 0):
        print(f'NOTE: It is {now_et.strftime("%H:%M")} ET — open session target is 9:31 AM ET.')
        print()

from config import Config
from data.market import fetch_market_snapshot
from data.news import fetch_news
from data.options import fetch_options_context
from llm.context import build_context
from llm.prompts import build_system_prompt
from state.portfolio import PortfolioState, STATE_FILE
from strategies.config import STRATEGIES
from trading.positions import fetch_live_prices
from universe.config import UNIVERSE
from alpaca.trading.client import TradingClient

cfg = Config.from_env()
state = PortfolioState.load(STATE_FILE)
trading_client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)
live_prices = fetch_live_prices(trading_client)
if live_prices:
    print(f'Live positions ({len(live_prices)}):')
    for sym, (cur, pl, plpc) in live_prices.items():
        flag = '  *** STOP-LOSS ***' if plpc < -0.30 else ''
        print(f'  {sym}  current=${cur:.2f}  unrealized=${pl:+.0f} ({plpc:+.1%}){flag}')
    print()

active = [s for s in UNIVERSE if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)]
print(f'Active universe ({len(active)} symbols): {[s.ticker for s in active]}')
print(f'Total open positions: {state.total_open_positions()}')
print()

all_news_tickers = {'SPY', 'QQQ'}
for s in active:
    all_news_tickers.add(s.ticker)
    all_news_tickers.update(s.sector_etfs)
    all_news_tickers.update(s.peers)
all_news = fetch_news(cfg, symbols=sorted(all_news_tickers), limit=50)
print(f'Fetched {len(all_news)} news items for {len(all_news_tickers)} tickers (shared pool)')
print()

for symbol_cfg in active:
    ticker = symbol_cfg.ticker
    market = fetch_market_snapshot(cfg, symbol=ticker)
    print(f'==== {ticker}: ${market.price}  ({market.change_pct:+.2f}%)  VIXY: {market.vix_proxy} ====')
    print()

    relevant = {ticker} | set(symbol_cfg.sector_etfs) | set(symbol_cfg.peers) | {'SPY', 'QQQ'}
    symbol_news = [n for n in all_news if not n.symbols or any(s in relevant for s in n.symbols)]

    for strategy in STRATEGIES:
        if strategy.name in symbol_cfg.skip_strategies:
            print(f'  [{strategy.name.upper()}] skipped (skip_strategies)')
            continue
        options = fetch_options_context(
            cfg, market.price, underlying=ticker,
            strike_radius_pct=symbol_cfg.strike_radius_pct,
            dte_min=strategy.dte_min, dte_max=strategy.dte_max,
            expiry_schedule=symbol_cfg.expiry_schedule,
        )
        positions = state.get_positions(ticker, strategy.name)
        ctx = build_context(SESSION, market, options, symbol_news, positions, strategy, state, symbol_cfg=symbol_cfg, live_prices=live_prices)
        sys_prompt = build_system_prompt(strategy, state, symbol=ticker, symbol_cfg=symbol_cfg)
        print(f'=== {ticker}/{strategy.name.upper()} | expiry={options.expiration} | {options.dte} DTE | {len(positions)} open pos ===')
        print(sys_prompt[:400])
        print('...')
        print(ctx)
        print('=' * 80)
        print()
