"""
One-time P&L backfill: rebuilds stats and decision_history outcomes from Alpaca order history.

Maps each OCC contract to symbol:strategy via journal JSONL files (order_placed events),
then FIFO-matches buys to sells to compute realized P&L.

Safe to re-run — resets stats to zero and rebuilds from scratch each time.

    python backfill_pnl.py
"""
import json, glob
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from config import Config
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import GetOrdersRequest
from alpaca.trading.enums import QueryOrderStatus
from state.portfolio import PortfolioState, STATE_FILE, _ticker_from_occ, StrategyStats, _state_key

cfg = Config.from_env()
client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)

# ── Step 1: Build contract → symbol:strategy map from journal ─────────────────
log_dir = Path('journal/logs')
contract_to_key = {}   # occ_symbol -> "symbol:strategy"
contract_to_entry = {} # occ_symbol -> entry_price (from order_placed events)

for jf in sorted(glob.glob(str(log_dir / 'trades_*.jsonl'))):
    for line in open(jf, encoding='utf-8'):
        try:
            d = json.loads(line)
        except Exception:
            continue
        if d.get('event') == 'order_placed':
            contract = d.get('contract') or d.get('data', {}).get('contract')
            symbol   = d.get('symbol')   or d.get('data', {}).get('symbol')
            strategy = d.get('strategy') or d.get('data', {}).get('strategy')
            if contract and symbol and strategy and strategy != 'unknown':
                contract_to_key[contract] = _state_key(symbol, strategy)

print(f'Journal: mapped {len(contract_to_key)} contracts to symbol:strategy')

# ── Step 2: Fetch all filled option orders from Alpaca ────────────────────────
print('Fetching filled orders from Alpaca...')
req = GetOrdersRequest(
    status=QueryOrderStatus.CLOSED,
    after=datetime(2026, 5, 25, tzinfo=timezone.utc),
    limit=500,
)
orders = client.get_orders(filter=req)
filled = [o for o in orders if str(o.status) in ('OrderStatus.FILLED', 'filled')]
option_orders = [o for o in filled if len(o.symbol) > 10]
print(f'Found {len(option_orders)} filled options orders.')
print()

# ── Step 3: FIFO P&L per contract ─────────────────────────────────────────────
contract_trades = defaultdict(list)
for o in sorted(option_orders, key=lambda x: x.filled_at or x.created_at):
    contract_trades[o.symbol].append(o)

realized = {}  # occ_symbol -> (pnl, entry_avg, exit_avg, qty_closed)

for sym, trades in contract_trades.items():
    buy_queue = []
    pnl = 0.0
    qty_closed = 0.0
    entry_total = exit_total = 0.0

    for o in trades:
        side = str(o.side)
        qty  = float(o.filled_qty or o.qty or 0)
        price = float(o.filled_avg_price or 0)
        if 'BUY' in side.upper():
            buy_queue.append([qty, price])
            entry_total += qty * price
        else:
            remaining = qty
            while remaining > 0 and buy_queue:
                bq, bp = buy_queue[0]
                take = min(remaining, bq)
                pnl += (price - bp) * take * 100
                qty_closed += take
                exit_total += take * price
                remaining -= take
                buy_queue[0][0] -= take
                if buy_queue[0][0] <= 0:
                    buy_queue.pop(0)

    if qty_closed > 0:
        realized[sym] = round(pnl, 2)

# ── Step 4: Reset stats and rebuild ───────────────────────────────────────────
state = PortfolioState.load(STATE_FILE)

# Reset all stats to zero — we're rebuilding from scratch
for key in state.stats:
    state.stats[key] = StrategyStats()

# Also reset any decision record outcomes so we can re-stamp them cleanly
for key, records in state.decision_history.items():
    for rec in records:
        if rec.occ_symbol and rec.occ_symbol in realized:
            rec.pnl = None
            rec.outcome = None

total_pnl = 0.0
skipped = []

for occ_sym, pnl in realized.items():
    key = contract_to_key.get(occ_sym)
    if not key:
        # Fallback: derive from OCC ticker, pick any matching key in stats
        ticker = _ticker_from_occ(occ_sym)
        matches = [k for k in state.stats if k.startswith(f'{ticker}:')]
        key = matches[0] if matches else f'{ticker}:unknown'
        skipped.append((occ_sym, pnl, key, 'guessed'))

    symbol, _, strategy = key.partition(':')
    stats = state._ensure_symbol_strategy(symbol, strategy)
    stats.realized_pnl = round(stats.realized_pnl + pnl, 2)
    stats.trade_count += 1
    if pnl > 0:
        stats.win_count += 1
    total_pnl += pnl

    # Stamp matching decision record
    for rec in state.decision_history.get(key, []):
        if rec.occ_symbol == occ_sym and rec.pnl is None:
            rec.pnl = pnl
            rec.outcome = 'profit' if pnl > 0 else 'loss'
            break

state.save(STATE_FILE)

# ── Step 5: Report ────────────────────────────────────────────────────────────
print('=== P&L PER CONTRACT ===')
for occ_sym, pnl in sorted(realized.items(), key=lambda x: x[1]):
    key = contract_to_key.get(occ_sym, f'{_ticker_from_occ(occ_sym)}:?')
    marker = ' (guessed key)' if occ_sym in [s[0] for s in skipped] else ''
    print(f'  {occ_sym:<32}  [{key:<20}]  P&L=${pnl:+,.0f}{marker}')

print()
if skipped:
    print(f'WARNING: {len(skipped)} contracts had no journal entry — key was guessed:')
    for s in skipped:
        print(f'  {s[0]}  pnl=${s[1]:+,.0f}  → {s[2]}')
    print()

print('=== REBUILT STATS ===')
total_trades = total_wins = 0
for key, s in sorted(state.stats.items()):
    if s.trade_count > 0:
        wr = s.win_count / s.trade_count * 100
        print(f'  {key:<22}  trades={s.trade_count}  wins={s.win_count}  win%={wr:.0f}%  pnl=${s.realized_pnl:+,.0f}')
        total_trades += s.trade_count
        total_wins += s.win_count

wr_total = total_wins / total_trades * 100 if total_trades else 0
print()
print(f'TOTAL: trades={total_trades}  wins={total_wins}  win%={wr_total:.0f}%  realized_pnl=${total_pnl:+,.0f}')
print()
print(f'State saved to {STATE_FILE}')
