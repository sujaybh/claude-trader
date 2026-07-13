# Arm 8 — Sniper's Ledger (event windows × settleable beliefs)

## Theory being tested

Two ideas fused, because each fixes the other's weakness:

1. **Event Sniper:** essentially all historical profit came from event-adjacent trades
   (MU, AVGO earnings momentum; CDNS sector catalyst); essentially all losses came from
   eventless narrative trades. So: trading is ONLY allowed inside event windows
   (T−5 to T+2 around earnings/CPI/FOMC/NFP). No window → no prompt is even generated.
2. **Belief Ledger:** P&L is a noisy teacher (right thesis + bad fill = loss; wrong
   thesis + luck = win). So the arm's worldview is stored as **settleable claims** graded
   by a Brier score, independent of P&L. Event-scoped beliefs settle FAST (days, not
   weeks), which is what makes the Brier data accumulate quickly enough to matter.

This is the league's most sophisticated arm and the leading candidate to win.

## Model assignment

**Claude** (judgment-heavy: writing falsifiable claims and anti-claims).

## Files to create

- `experiments/arm8_build_prompt.py` — session prompt generator (only fires inside windows)
- `experiments/arm8_apply.py` — parses response, updates beliefs, executes trades
- `experiments/arm8_settle.py` — weekend slow-clock: settles due beliefs, computes Brier
- `experiments/arms/arm8/beliefs.json` — the belief ledger

## The belief schema (`beliefs.json`)

```json
{
  "beliefs": [
    {
      "id": "B-0001",
      "created": "2026-07-07",
      "claim": "MU closes above 950 on or before 2026-07-17 (post-earnings momentum)",
      "prob": 0.65,
      "anti_claim": "MU fades below 900 by 2026-07-17 as the beat was priced in",
      "anti_prob": 0.20,
      "falsifier": "MU guides next-quarter revenue below consensus",
      "event": {"ticker": "MU", "date": "2026-07-09", "type": "earnings"},
      "settles": "2026-07-17",
      "status": "open",
      "outcome": null,
      "brier": null,
      "trades": ["arm8-20260707-MU-1"]
    }
  ],
  "calibration": {"n_settled": 0, "brier_mean": null, "buckets": {}}
}
```

Rules encoded in `arm8_apply.py` (never trust the prompt to enforce them):
- A claim MUST be objectively checkable from a price snapshot on the settle date
  (reject claims containing words like "probably", "roughly", "sentiment").
  Implementation: claim must match the pattern `<TICKER> closes (above|below) <number>
  on or before <date>` — enforce with a regex. This constraint is what makes settlement
  mechanical.
- `settles` must be ≤ 14 days out.
- Every belief MUST have a non-empty `anti_claim` with its own probability.
- A trade may only be opened if it expresses a belief with
  `calibrated_prob >= 0.60` (see calibration below).

## Session flow (open sessions only)

### `arm8_build_prompt.py --snapshot <path>`

1. Determine active windows: for each ticker, `events.in_window(ticker, date, calendar)`
   OR `iv_kink_alert(screener_row)` (the IV-kink detector catches events missing from
   the calendar). Collect tickers in a window. **If none: print "no windows, no prompt"
   and exit — this is the normal case and costs zero tokens.**
2. Build the prompt containing, per windowed ticker: the event (name, date, T−n),
   price/5-day/sector-relative context, expected move, contract menu (same builder as
   Arm 2 — import it, don't copy it), top 5 headlines.
3. Include the CURRENT belief ledger (open beliefs only) and the calibration table.
4. Prompt asks the model to do three things, output as one JSON:
   - `belief_updates`: for each open belief, `"confirmed" | "weakened" | "falsified"`
     with a one-line reason (evidence log).
   - `new_beliefs`: 0–2 new beliefs in the exact schema (claim regex enforced on apply).
   - `trades`: 0–1 trade, `{belief_id, pick: "<TICKER>-CALL|PUT|PASS"}` — the trade MUST
     reference a belief id.

### `arm8_apply.py --snapshot <path>`

1. Parse response. Validate every new claim against the regex; reject invalid ones
   (log them — rejected claims are a model-quality signal).
2. Append evidence notes to beliefs; a `"falsified"` update sets `status: "falsified"`
   and force-closes any linked open positions at the next fast_clock run (add the
   position ids to a `force_close` list the fast_clock reads —
   `experiments/arms/arm8/force_close.json`).
3. For a proposed trade: compute **calibrated probability** =
   `raw prob adjusted by the calibration table` (see below). Gate at 0.60. Execute via
   the standard menu/fill/ledger path (cost ≤ $5,000, ≤ 2 open, qty formula standard).
4. Link the trade id into the belief's `trades` list.

## Weekend slow clock — `arm8_settle.py`

Run Saturdays. For every open belief whose `settles` date has passed:
1. Determine outcome mechanically from the most recent snapshot (the claim regex
   guarantees this is possible: compare the ticker's close to the threshold).
2. `brier = (prob − outcome)²` where outcome ∈ {0, 1}. Store it.
3. Also settle the anti-claim the same way (its Brier is tracked separately in
   `calibration.buckets["anti"]` — if anti-claims are consistently better calibrated
   than claims, that's a finding worth its own postmortem).
4. Update the calibration table: bucket beliefs by stated prob (0.5–0.6, 0.6–0.7,
   0.7–0.8, 0.8+) and record realized frequency per bucket.
   **Calibrated probability** for gating = realized frequency of the bucket the raw prob
   falls in (fall back to raw prob until a bucket has ≥ 5 settled beliefs).
5. Expire beliefs older than 21 days regardless (status `"expired"`, no Brier).
6. Print a settlement report; `scoreboard.py` reads `calibration` for the Arm 8 row.

## Exits

`fast_clock.py` standard rules PLUS the `force_close.json` mechanism (falsified belief →
linked positions close at next fast_clock run, reason `"decision"`).

## Why this can win

- It only trades where the historical alpha actually was (events).
- It is the only arm whose judgment is *graded independently of P&L* — after ~20 settled
  beliefs the gate uses the system's OWN measured calibration, not the model's self-report.
  This is also the deepest model-agnosticism device in the league: swap the model and the
  calibration table re-learns the new model's bias automatically.

## Acceptance tests

1. No windows active → build_prompt exits without output (zero cost).
2. Seed calendar with a fake event 3 days out → prompt generates with the menu.
3. Hand-write a response with one valid new belief + one invalid claim ("MU will
   probably rally") → apply accepts the first, rejects the second.
4. Seed a belief with `settles` yesterday, claim "SPY closes above 1 on or before ..." →
   settle marks outcome 1, brier = (prob−1)².
5. Falsify a belief linked to an open position → next fast_clock closes the position.
