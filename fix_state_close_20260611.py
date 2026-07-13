"""
One-time cleanup script for 2026-06-11 close session.
Removes phantom positions (limit orders never filled) from portfolio.json
and logs the manually-closed AMAT PUT and LRCX PUT positions to the journal.
"""
import json
from datetime import datetime
import pytz

ET = pytz.timezone('America/New_York')
now_iso = datetime.now(ET).isoformat()

STATE_FILE = 'state/portfolio.json'

with open(STATE_FILE, 'r') as f:
    state = json.load(f)

# These two positions existed in local state but were never filled in Alpaca:
# - QCOM260626P00212500: DAY limit order from 2026-06-09, expired unfilled
# - AMAT260626C00525000: DAY limit order from 2026-06-11 open, cancelled unfilled
PHANTOM_POSITIONS = {'QCOM260626P00212500', 'AMAT260626C00525000'}

before = len(state['positions'])
state['positions'] = [
    p for p in state['positions']
    if p['occ_symbol'] not in PHANTOM_POSITIONS
]
after = len(state['positions'])
print(f'Removed {before - after} phantom positions (never filled in Alpaca)')
print(f'Remaining positions: {[p["occ_symbol"] for p in state["positions"]]}')

with open(STATE_FILE, 'w') as f:
    json.dump(state, f, indent=2)
print('State saved.')

# Log the AMAT PUT and LRCX PUT manual closes to journal
from journal.logger import JournalLogger
journal = JournalLogger()

journal.log_event('order_placed', {
    'symbol': 'AMAT', 'strategy': 'unknown',
    'order_id': 'f930c0c6-9fc9-4eae-9bd3-643147438395',
    'contract': 'AMAT260626P00460000',
    'qty': '2', 'side': 'sell', 'status': 'pending_new',
    'note': 'manual close via close_position — old phantom position not tracked in local state',
})
journal.log_event('order_placed', {
    'symbol': 'LRCX', 'strategy': 'unknown',
    'order_id': 'dcd17a46-98b7-47b1-8349-a3795686439c',
    'contract': 'LRCX260626P00310000',
    'qty': '2', 'side': 'sell', 'status': 'pending_new',
    'note': 'manual close via close_position — old phantom position not tracked in local state',
})
print('Journal entries written for AMAT PUT and LRCX PUT manual closes.')

# Final state check
print('\n=== FINAL STATE ===')
with open(STATE_FILE, 'r') as f:
    final = json.load(f)
if not final['positions']:
    print('  NO OPEN POSITIONS')
else:
    for p in final['positions']:
        print(f'  [{p["symbol"]}/{p["strategy"]}] {p["occ_symbol"]}  qty={p["quantity"]}  entry=${p["entry_price"]}')
