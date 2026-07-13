# Arm 7 — The Mirror (fade the control; pure code, zero LLM)

## Theory being tested

The control's historical 38% win rate might not be noise — it might be **reliable
anti-alpha**. If the current system systematically buys tops and sells bottoms (chasing
narratives late), then taking the opposite side of every trade it opens should be
profitable. Arm 7 brackets Arm 0 from below, the way Arm 1 brackets it with randomness.

If Arm 7 wins the league, the finding is hilarious but actionable: keep the current
system exactly as is and invert its output.

## Model assignment

None. Pure Python — it is a transform of Arm 0's exported decisions.

## File to create

`experiments/arm7_mirror.py`

**Usage:** `python experiments/arm7_mirror.py --snapshot <path>`
Run at each session AFTER Arm 0's session completes (it reads Arm 0's decision exports).

## Algorithm (exact)

1. Load the snapshot. Load `experiments/arms/arm7/ledger.json`.
2. Scan `experiments/arms/arm0/decisions/` for files matching today's date and session
   that have not been processed yet. Track processed files in
   `experiments/arms/arm7/processed.json` (a simple list of filenames).
3. For each new Arm 0 decision:
   - If `action` is not `buy_call` or `buy_put` → record as processed, skip (holds and
     sells are not mirrored).
   - **Invert the direction:** `buy_call` → we buy a PUT on the same ticker;
     `buy_put` → we buy a CALL.
   - Contract selection: from the snapshot's medium chain for that ticker, the contract
     of the inverted type with delta in [0.40,0.60] (calls) / [-0.60,-0.40] (puts) and
     the smallest spread, passing `fills.is_tradeable`. (Do NOT try to mirror Arm 0's
     exact strike/expiry — mirror the *directional bet*, expressed through the league's
     standard instrument choice.)
   - Position cap: max 2 open. If full, log `action: "pass", rationale: "cap"` — do not
     queue.
   - Sizing: standard — `qty = max(1, int(2500/(mid*100)))`, cost ≤ $5,000, qty ≤ 5.
   - Fill, book, write decision file (standard schema) with
     `meta: {"mirrored_file": "<arm0 decision filename>", "arm0_direction": "...", "inverted_to": "..."}`.
4. Mark all processed filenames, save ledger.

## Exits

`fast_clock.py` owns all exits (stop/TP/DTE/expiry). Do NOT mirror Arm 0's sells — the
mirrored position's lifecycle is independent. (Mirroring exits would couple the books and
muddy attribution; the standard exit discipline is part of every virtual arm.)

## Edge cases

- Arm 0 opens two positions the same session (e.g. SPY/medium and SPY/long, same
  direction): mirror only the FIRST per ticker per session; log the second as
  `action: "skipped_duplicate"`.
- Arm 0's ticker has no tradeable inverted contract: log `rejected` with the reason.
- Arm 0 goes weeks without opening anything (all holds): Arm 7 does nothing. Its trade
  count will lag; the scoreboard's 8-trade culling exemption covers this.

## Interpretation guide

- Arm 7 expectancy ≈ −(Arm 0 edge) − costs. Three outcomes:
  - Arm 7 clearly positive → Arm 0 has *negative* selection skill (fade it or retrain it).
  - Arm 7 clearly negative while Arm 0 is also negative → both sides lose; the bleed is
    structural costs (spreads/theta), confirming Arm 1's story.
  - Arm 7 ≈ 0 → Arm 0's direction calls are noise.

## Acceptance test

1. Place a fake Arm 0 decision file (`buy_call` on NVDA) in `arms/arm0/decisions/` with
   today's date; run the mirror on a frozen snapshot; verify a PUT position opens in
   `arms/arm7/ledger.json` and the decision file records both directions.
2. Run again — nothing happens (idempotent via `processed.json`).
