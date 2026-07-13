import json, os, glob
from collections import Counter, defaultdict

log_dir = r'C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone\journal\logs'

orders = []
decisions = []

for f in sorted(glob.glob(log_dir + r'\trades_*.jsonl')):
    date = os.path.basename(f).replace('trades_','').replace('.jsonl','')
    for line in open(f, encoding='utf-8'):
        try:
            d = json.loads(line)
        except Exception:
            continue
        ev = d.get('event','')
        data = d.get('data', d)
        if ev == 'order_placed':
            orders.append({'date': date, **data})
        elif ev == 'llm_decision':
            decisions.append({'date': date, **data})

print(f'Total orders placed: {len(orders)}')
print(f'Total LLM decisions logged: {len(decisions)}')
print()
print('=== ALL ORDERS ===')
for o in orders:
    ts = str(o.get('ts', o['date']))[:16]
    sym = o.get('symbol','?') + '/' + o.get('strategy','?')
    side = str(o.get('side','?'))
    contract = o.get('contract','?')
    qty = o.get('qty','?')
    print(f'  {ts}  {sym:<16}  {side:<22}  {contract:<30}  qty={qty}')

print()
print('=== DECISION ACTION SUMMARY ===')
action_counts = Counter(d.get('action') for d in decisions)
for k, v in sorted(action_counts.items()):
    print(f'  {k}: {v}')

print()
print('=== DECISIONS BY DATE ===')
by_date = defaultdict(Counter)
for d in decisions:
    by_date[d['date']][d.get('action','?')] += 1
for dt in sorted(by_date):
    counts = dict(by_date[dt])
    print(f'  {dt}: {counts}')

print()
state = json.load(open(r'C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone\state\portfolio.json', encoding='utf-8'))
positions = state.get('positions', [])
print('=== OPEN POSITIONS ===')
if positions:
    for p in positions:
        print(f'  [{p["symbol"]}/{p["strategy"]}] {p["occ_symbol"]}  qty={p["quantity"]}  entry=${p["entry_price"]}  opened={p["opened_at"][:10]}  expires={p["target_exit_date"]}')
else:
    print('  (none)')
print(f'Total open: {len(positions)}')

print()
print('=== REALIZED P&L BY SYMBOL/STRATEGY ===')
stats = state.get('stats', {})
total_pnl = 0.0
total_trades = 0
total_wins = 0
for k, v in sorted(stats.items()):
    tc = v.get('trade_count', 0)
    wc = v.get('win_count', 0)
    pnl = v.get('realized_pnl', 0.0)
    if tc > 0:
        total_pnl += pnl
        total_trades += tc
        total_wins += wc
        wr = wc/tc*100 if tc else 0
        print(f'  {k:<20}  trades={tc}  wins={wc}  win%={wr:.0f}%  pnl=${pnl:.2f}')
print()
wr_total = total_wins/total_trades*100 if total_trades else 0
print(f'TOTAL: trades={total_trades}  wins={total_wins}  win%={wr_total:.0f}%  realized_pnl=${total_pnl:.2f}')
