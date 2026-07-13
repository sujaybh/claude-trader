# Arm 1 — Coin-Flip Harness (pure code, zero LLM)

## Theory being tested

**The most uncomfortable hypothesis in the league:** that the historical losses came from
structure (no stops, illiquid chains, oversized positions, no exit discipline), not from
bad stock-picking — and that random direction + strict discipline beats the current
system. If Arm 1 beats Arm 0, the LLM's directional judgment (as currently prompted) adds
zero or negative value, and the league's real finding is "fix the harness, the model was
never the problem."

This is the experiment's scientific control. It must be implemented with **no judgment
anywhere** — every choice is deterministic.

## Model assignment

None. Pure Python. Costs zero tokens forever.

## File to create

`experiments/arm1_coinflip.py`

**Usage:** `python experiments/arm1_coinflip.py --snapshot <path>` (run at open sessions
only; close sessions and all exits are handled by `fast_clock.py`).

## Algorithm (exact — no deviations)

1. Load the snapshot and the screener output for the same date/session
   (`{date}_{session}_screen.json`). If the screener file is missing, run screener first.
2. Load `experiments/arms/arm1/ledger.json`.
3. If the ledger already has 2 open positions: write a decision file with
   `action: "pass", rationale: "at position cap"` and exit.
4. Candidate selection: take the screener's top 4 tickers by score.
5. For each candidate in rank order, until one trade is placed (max ONE new position per
   session):
   a. **Direction (the coin flip):** deterministic hash —
      ```python
      import hashlib
      h = hashlib.sha256(f"{date}:{ticker}".encode()).hexdigest()
      direction = 'call' if int(h, 16) % 2 == 0 else 'put'
      ```
      Deterministic so the run is reproducible; effectively random with respect to the market.
   b. **Contract selection:** in the ticker's `medium` chain, among contracts of that
      direction with delta in [0.40, 0.60] for calls or [-0.60, -0.40] for puts, pick the
      one with the smallest spread. If none exists, skip to the next candidate.
   c. **Tradeability:** `fills.is_tradeable(contract)` must pass. Otherwise log a
      `rejected` decision and move to the next candidate.
   d. **Sizing:** `qty = max(1, int(2500 / (mid * 100)))`, capped so total cost ≤ $5,000
      and qty ≤ 5.
   e. **Fill and book:** `fills.fill_price(contract, 'buy')` →
      `ledger.open_position(...)`.
6. Write the decision file to `experiments/arms/arm1/decisions/` in the standard schema
   with `model: "none"` and `meta: {"hash_direction": direction, "screener_rank": rank}`.
7. Save the ledger.

## Exits

Arm 1 NEVER decides exits. `fast_clock.py` owns all of them (stop -30%, TP +40%,
DTE ≤ 1, expiry). This is intentional: the arm tests *pure mechanical discipline*.

## What this arm must never do

- No news reading, no trend logic, no filters beyond delta band + tradeability.
  If the implementer feels tempted to add "but only if the trend agrees" — DON'T. Any
  intelligence added here destroys the arm's scientific value.
- Never more than 1 new position per session, 2 open total.

## Interpretation guide (for the scoreboard reader)

- Arm 1 expectancy ≈ −(spread cost + theta drift) + discipline effect. It should lose
  slightly in a fair market. If it *beats* Arm 0 despite random direction, Arm 0's
  judgment layer is negative-alpha.
- Compare with Arm 2 (same harness + LLM direction): `Arm2 − Arm1` = the isolated value
  of constrained LLM judgment. This subtraction is the single most informative number the
  league produces.

## Acceptance test

Run twice on the same frozen snapshot: identical decisions both times (determinism).
Verify a position opens in `arms/arm1/ledger.json` with cost ≤ $5,000 and a decision
file exists with `meta.hash_direction` populated. Then run `fast_clock.py` and verify
the position gets marked.
