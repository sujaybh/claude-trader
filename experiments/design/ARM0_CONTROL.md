# Arm 0 — Control (the current system, on a diet)

## Theory being tested

None — this is the baseline. Every other arm's results are meaningless without it.
It keeps trading the **real Alpaca paper account** using the existing runbook
(`CLAUDE_TRADER.md`), so it also anchors the league's simulated fills to reality.

## Model assignment

Claude (it's the existing Claude Code runbook, unchanged).

## Changes required (the ONLY arm that touches files outside `experiments/`)

### 1. Universe diet

In `.env`, set:

```
TRADE_UNIVERSE=SPY,NVDA,AMD,AVGO,TSM,MU,SMH,SOXX
```

Rationale: cuts the control's token cost roughly in half. The remaining 9 tickers
produced almost exclusively wide-spread holds historically. This does NOT invalidate the
baseline: the experiment tests the *decision process*, not universe breadth, and the
snapshot still covers all 17 tickers for the other arms.

### 2. Decision export (so Arm 7 can mirror it)

In `step3.py`, immediately after the line that logs `journal.log_event('llm_decision', ...)`
inside the main symbol/strategy loop, add a block that ALSO writes the decision to the
league's format:

```python
# League export: Arm 7 (Mirror) reads these
_league_dir = os.path.join('experiments', 'arms', 'arm0', 'decisions')
os.makedirs(_league_dir, exist_ok=True)
_dec_file = f"{datetime.now(ET).strftime('%Y-%m-%d')}_{SESSION}_{ticker}_{strategy.name}.json"
with open(os.path.join(_league_dir, _dec_file), 'w', encoding='utf-8') as _f:
    json.dump({
        'arm': 'arm0', 'date': datetime.now(ET).strftime('%Y-%m-%d'), 'session': SESSION,
        'model': 'claude', 'ticker': ticker, 'strategy': strategy.name,
        'action': raw.get('action'), 'direction': ('call' if raw.get('action') == 'buy_call'
                   else 'put' if raw.get('action') == 'buy_put' else None),
        'occ': raw.get('close_symbol'), 'qty': raw.get('quantity'),
        'expiration': raw.get('expiration'), 'strike': raw.get('strike'),
        'rationale': (raw.get('reasoning') or '')[:300], 'meta': {}
    }, _f, indent=2)
```

Add `import os` at the top of `step3.py` if not present. **Change nothing else in step3.py.**

### 3. Ledger shadow (optional but recommended)

Arm 0 trades real paper money, but the scoreboard compares equity curves. Create
`experiments/arms/arm0/ledger.json` in the standard schema, and have the weekend session
manually sync its `closed` list from Alpaca fills (the existing `backfill_pnl.py` logic
already computes FIFO P&L from Alpaca — reuse its output). If this is too fiddly, the
scoreboard may read Arm 0's stats from `state/portfolio.json` stats block instead; add
that fallback to `scoreboard.py`.

## Session procedure (unchanged)

Run `CLAUDE_TRADER.md` exactly as today at open and close, including the Session Brief
(Step 1.5). The only visible differences: 8 tickers instead of 17, and decision JSONs
appearing in `experiments/arms/arm0/decisions/`.

## What success/failure looks like

- If Arm 0 ends up mid-table: the current system is mediocre but not broken.
- If Arms 1 (coin-flip) or 7 (mirror) beat it: the LLM layer as currently prompted is
  destroying value — the harness arms' results tell you what to replace it with.
- Arm 0 cannot be culled at week 4 (it is the baseline). It CAN be replaced at promotion
  time.

## Acceptance test

Run one session end-to-end. Verify:
1. Only 8 tickers processed.
2. `experiments/arms/arm0/decisions/` contains one JSON per ticker/strategy with the exact
   schema above.
3. The real paper account behavior is otherwise identical to before.
