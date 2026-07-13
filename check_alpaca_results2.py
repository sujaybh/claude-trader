"""Fixed P&L calculation — handles partial closes correctly, flags non-options trades."""
import json
from datetime import datetime, timezone
from collections import defaultdict

from config import Config
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import GetOrdersRequest
from alpaca.trading.enums import QueryOrderStatus

cfg = Config.from_env()
client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)

req = GetOrdersRequest(
    status=QueryOrderStatus.CLOSED,
    after=datetime(2026, 5, 25, tzinfo=timezone.utc),
    limit=500,
)
orders = client.get_orders(filter=req)
filled = [o for o in orders if str(o.status) in ('OrderStatus.FILLED', 'filled')]

# Separate options (have expiry/strike in symbol) from equities
def is_option(sym):
    # OCC symbols are 21 chars, equities are short
    return len(sym) > 10

equity_orders = [o for o in filled if not is_option(o.symbol)]
option_orders  = [o for o in filled if is_option(o.symbol)]

if equity_orders:
    print('=== NON-OPTIONS ORDERS (unexpected — review these) ===')
    for o in equity_orders:
        ts = (o.filled_at or o.created_at).strftime('%Y-%m-%d %H:%M')
        print(f'  {ts}  {str(o.side):<22}  {o.symbol:<10}  qty={float(o.filled_qty or 0):.0f}  fill=${float(o.filled_avg_price or 0):.2f}')
    print()

# FIFO P&L per contract
print('=== OPTIONS P&L (FIFO per contract) ===')

contract_orders = defaultdict(list)
for o in sorted(option_orders, key=lambda x: x.filled_at or x.created_at):
    contract_orders[o.symbol].append(o)

total_pnl = 0.0
wins = losses = 0
open_positions = []

rows = []
for sym, sym_orders in sorted(contract_orders.items()):
    buy_queue = []   # (qty, price)
    sell_queue = []

    for o in sym_orders:
        side = str(o.side)
        qty = float(o.filled_qty or o.qty or 0)
        price = float(o.filled_avg_price or 0)
        if 'BUY' in side.upper():
            buy_queue.append([qty, price])
        else:
            sell_queue.append([qty, price])

    # Match sells against buys FIFO
    pnl = 0.0
    matched = 0.0
    buy_copy = [[q, p] for q, p in buy_queue]
    for sq, sp in sell_queue:
        remaining = sq
        while remaining > 0 and buy_copy:
            bq, bp = buy_copy[0]
            take = min(remaining, bq)
            pnl += (sp - bp) * take * 100
            matched += take
            remaining -= take
            buy_copy[0][0] -= take
            if buy_copy[0][0] <= 0:
                buy_copy.pop(0)

    total_bought = sum(q for q, _ in buy_queue)
    total_sold   = sum(q for q, _ in sell_queue)

    if total_sold == 0:
        status = 'OPEN  '
        open_positions.append(sym)
    elif total_bought > total_sold:
        status = 'OPEN  '  # partial close
        open_positions.append(sym)
    else:
        status = 'WIN   ' if pnl > 0 else 'LOSS  '
        total_pnl += pnl
        if pnl > 0:
            wins += 1
        else:
            losses += 1

    ts_first = (sym_orders[0].filled_at or sym_orders[0].created_at).strftime('%Y-%m-%d')
    ts_last  = (sym_orders[-1].filled_at or sym_orders[-1].created_at).strftime('%Y-%m-%d')

    pnl_str = f'P&L=${pnl:+,.0f}' if 'OPEN' not in status else 'still open'
    rows.append((status, sym, ts_first, ts_last, total_bought, total_sold, pnl, pnl_str))
    print(f'  [{status}] {sym}  ({ts_first} → {ts_last})  '
          f'bought={total_bought:.0f}  sold={total_sold:.0f}  {pnl_str}')

print()
closed = wins + losses
wr = wins / closed * 100 if closed else 0
print('=== SUMMARY ===')
print(f'  Closed trades:      {closed}  (wins={wins}  losses={losses}  win%={wr:.0f}%)')
print(f'  Total realized P&L: ${total_pnl:+,.2f}')
print()

print('=== OPEN / PARTIAL POSITIONS (in Alpaca) ===')
positions = client.get_all_positions()
opt_positions = [p for p in positions if is_option(p.symbol)]
equity_positions = [p for p in positions if not is_option(p.symbol)]
if equity_positions:
    print('  NON-OPTIONS (unexpected):')
    for p in equity_positions:
        print(f'    {p.symbol}  qty={p.qty}  unreal=${float(p.unrealized_pl or 0):+,.0f}')
total_unreal = 0.0
for p in opt_positions:
    unreal = float(p.unrealized_pl or 0)
    total_unreal += unreal
    pct = float(p.unrealized_plpc or 0) * 100
    print(f'  {p.symbol:<32}  qty={p.qty:<4}  entry=${float(p.avg_entry_price):.2f}  '
          f'now=${float(p.current_price or 0):.2f}  unreal=${unreal:+,.0f} ({pct:+.1f}%)')
print(f'  Total unrealized: ${total_unreal:+,.2f}')
print()
print(f'  Combined (realized + unrealized): ${total_pnl + total_unreal:+,.2f}')
