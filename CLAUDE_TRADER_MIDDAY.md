# Claude Trader — Midday Monitoring Session

Run at **12:30 PM ET** on weekdays to catch intraday losses before close.

**Midday is positions-only — no new entries.**

Working directory: `C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone`

---

## Purpose

Between open (9:31 AM) and close (3:50 PM) sessions, positions can move significantly. This 5–10 minute check:

- Surfaces any position down >30% that needs an early stop-loss
- Flags positions nearing the >40% gain threshold worth capturing at close
- Calls out any breaking news that changes the thesis of an existing position
- Lets you decide: cut now vs. hold to close session

No new positions are opened. No new options chains need fetching.

---

## Step 1 — Fetch live P&L and news

```powershell
$env:PYTHONIOENCODING="utf-8"
python step_midday.py
```

The script prints:
- All open positions with live unrealized P&L from Alpaca
- Any stop-loss flags (>30% loss)
- Any gain flags (>40% gain)
- Recent news for each position's underlying

---

## Step 2 — Make exit decisions

Read the output and make cut/hold decisions:

**For each open position, consider:**
- [ ] Is the loss > 30%? → Strongly prefer exit. If the thesis is completely broken, exit now.
- [ ] Is the gain > 40%? → Consider locking in profit now rather than waiting for close.
- [ ] Has a piece of news come out that invalidates the original thesis?
- [ ] Is there 1–3 hours left of market session? (a recovery is still possible for medium/long)
- [ ] Is this a SHORT position with ≤1 DTE? → If it's not working, get out. Theta will kill it.

**Hard rules for midday:**
1. If VIXY > 30: exit all losing positions immediately.
2. SHORT positions that are down > 20% midday → exit. No recovery time.
3. MEDIUM/LONG positions: only exit if loss > 30% OR thesis is clearly broken by news. These are designed to hold — don't panic-sell intraday noise.
4. If you're closing a position, use the exact OCC symbol from the output.

---

## Step 3 — Execute exits (if any)

If any positions need to be closed, paste decisions into `step3_midday.py` and run it:

```powershell
$env:PYTHONIOENCODING="utf-8"
python step3_midday.py
```

`step3_midday.py` is identical to `step3.py` but with `SESSION = 'midday'` and
`DECISIONS` pre-populated only with `sell_to_close` entries you want to execute.
Leave `DECISIONS = {}` if no exits are needed — it will still reconcile state.

**Template for step3_midday.py DECISIONS block:**
```python
DECISIONS = {
    # 'NVDA/medium': {
    #     'action': 'sell_to_close',
    #     'close_symbol': 'NVDA260710C00212500',
    #     'reasoning': 'Down 35% midday, catalyst reversed, exiting before close session.',
    #     'confidence': 0.90,
    #     'market_outlook': 'bearish',
    #     'expiration': None, 'strike': None, 'quantity': None,
    #     'order_type': 'market', 'limit_price': None,
    # },
}
```

---

## Step 4 — Log notes

Append a note to `journal/logs/midday_notes.md` about what you observed and why you did or didn't cut:

```
## 2026-06-27 12:32 PM ET
- NVDA/medium (NVDA260710C00212500): -38%, Nvidia guidance cut on Taiwan news. EXITED.
- AVGO/medium (AVGO260710C00412500): -12%, normal intraday chop, thesis intact. HOLD to close.
- VIXY: 22.1 (normal range)
```

This log becomes the institutional memory for why positions were held or cut mid-session.

---

## When NOT to run midday

- If you have 0 open positions: skip.
- If you ran the close session early (unusual) and already reconciled: skip.
- On high-volatility days where you already made decisions at open close: use judgment.
