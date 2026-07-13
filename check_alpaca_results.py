"""Pull closed orders and P&L from Alpaca for the investor-claude session period."""
import json
from datetime import datetime, timezone
from collections import defaultdict

from config import Config
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import GetOrdersRequest
from alpaca.trading.enums import OrderStatus, QueryOrderStatus

cfg = Config.from_env()
client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)

print(f'Paper trading: {cfg.paper_trading}')
print()

# --- Account overview ---
account = client.get_account()
print('=== ACCOUNT ===')
print(f'  Equity:          ${float(account.equity):,.2f}')
print(f'  Cash:            ${float(account.cash):,.2f}')
print(f'  Portfolio value: ${float(account.portfolio_value):,.2f}')
print(f'  Buying power:    ${float(account.buying_power):,.2f}')
print()

# --- Open positions ---
positions = client.get_all_positions()
print(f'=== OPEN POSITIONS ({len(positions)}) ===')
if positions:
    for p in positions:
        unreal = float(p.unrealized_pl or 0)
        unreal_pct = float(p.unrealized_plpc or 0) * 100
        print(f'  {p.symbol:<32}  qty={p.qty}  avg_entry=${float(p.avg_entry_price):.2f}  '
              f'current=${float(p.current_price or 0):.2f}  '
              f'unrealized=${unreal:+.2f} ({unreal_pct:+.1f}%)')
else:
    print('  (none)')
print()

# --- Closed orders since May 25 ---
req = GetOrdersRequest(
    status=QueryOrderStatus.CLOSED,
    after=datetime(2026, 5, 25, tzinfo=timezone.utc),
    limit=500,
)
orders = client.get_orders(filter=req)

filled = [o for o in orders if str(o.status) in ('OrderStatus.FILLED', 'filled')]
print(f'=== FILLED ORDERS since 2026-05-25 ({len(filled)}) ===')

# Group buys and sells by contract symbol to compute P&L
# contract -> list of (side, qty, price, ts)
contract_activity = defaultdict(list)
for o in sorted(filled, key=lambda x: x.filled_at or x.created_at):
    sym = o.symbol
    side = str(o.side)
    qty = float(o.filled_qty or o.qty or 0)
    price = float(o.filled_avg_price or 0)
    ts = (o.filled_at or o.created_at)
    ts_str = ts.strftime('%Y-%m-%d %H:%M') if ts else '?'
    contract_activity[sym].append({'side': side, 'qty': qty, 'price': price, 'ts': ts_str})
    print(f'  {ts_str}  {side:<22}  {sym:<32}  qty={qty:.0f}  fill=${price:.2f}  '
          f'value=${qty * price * 100:,.0f}')

print()
print('=== P&L PER CONTRACT ===')
total_pnl = 0.0
wins = 0
losses = 0
for sym, trades in sorted(contract_activity.items()):
    buys  = [(t['qty'], t['price'], t['ts']) for t in trades if 'BUY' in t['side'].upper()]
    sells = [(t['qty'], t['price'], t['ts']) for t in trades if 'SELL' in t['side'].upper()]
    if not buys or not sells:
        status = 'OPEN/PARTIAL'
        pnl_str = ''
    else:
        avg_buy  = sum(q * p for q, p, _ in buys)  / sum(q for q, _, __ in buys)
        avg_sell = sum(q * p for q, p, _ in sells) / sum(q for q, _, __ in sells)
        closed_qty = min(sum(q for q, _, __ in buys), sum(q for q, _, __ in sells))
        pnl = (avg_sell - avg_buy) * closed_qty * 100
        total_pnl += pnl
        if pnl > 0:
            wins += 1
            status = 'WIN '
        else:
            losses += 1
            status = 'LOSS'
        pnl_str = f'  P&L=${pnl:+,.0f}'
    buy_str  = ', '.join(f'{q:.0f}@${p:.2f}({ts})' for q,p,ts in buys)
    sell_str = ', '.join(f'{q:.0f}@${p:.2f}({ts})' for q,p,ts in sells)
    print(f'  [{status}] {sym}')
    print(f'          BUY:  {buy_str}')
    print(f'          SELL: {sell_str}{pnl_str}')

print()
total_trades = wins + losses
wr = wins / total_trades * 100 if total_trades else 0
print(f'=== SUMMARY ===')
print(f'  Closed round-trips: {total_trades}  wins={wins}  losses={losses}  win%={wr:.0f}%')
print(f'  Total realized P&L: ${total_pnl:+,.2f}')
print(f'  (Options P&L = price difference × qty × 100 multiplier)')
