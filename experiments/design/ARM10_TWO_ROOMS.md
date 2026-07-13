# Arm 10 — Two Rooms (cross-model agreement as the signal)

## Theory being tested

You are already paying for two model providers. Their **independent agreement** is a
signal neither produces alone: two differently-trained models reaching the same
directional conclusion from the same data is evidence the conclusion lives in the data
rather than in one model's stylistic bias. Trade only agreements; stand down on
disagreements.

Side payload: this arm produces the league's cleanest **model-agnosticism dataset** — a
daily log of where Claude and Gemini agree/disagree on identical structured prompts. Even
if the arm's P&L is mediocre, that log tells you which prompts are model-robust (useful
for every other arm).

## Model assignment

Both. One identical prompt answered twice: once in a Claude session, once in a Gemini
session. Neither sees the other's answer (hence "two rooms").

## Files to create

- `experiments/arm10_build_prompt.py` — generates ONE prompt file
- `experiments/arm10_merge.py` — reads BOTH responses, applies the agreement rule

## Session flow (open sessions)

### `arm10_build_prompt.py --snapshot <path>`

Reuse Arm 2's builder verbatim (import it) with two changes:
- Output path: `experiments/arms/arm10/prompts/{date}_{session}_prompt.md`
- Answer schema is simplified — direction only, per candidate (no single pick), because
  the merge step needs per-ticker comparisons:

```
Return exactly this JSON:
{
  "views": [
    {"ticker": "...", "view": "call" | "put" | "none",
     "conviction": "strong" | "lean",
     "reason": "<one line>"}
  ]
}
One entry per candidate ticker shown above. "none" means no directional edge.
```

### The two rooms

- Claude session runbook line: read the newest unanswered arm10 prompt, write the JSON to
  `..._response_claude.json`.
- Gemini session runbook line: same prompt, write to `..._response_gemini.json`.
- ORDER INDEPENDENCE: neither response file may exist before the other is written —
  practically, just never show one model the other's file. The merge step only runs when
  both files exist.

### `arm10_merge.py --snapshot <path>`

1. Wait-check: if either response file is missing, print which and exit 0 (the scheduler
   just runs it again later).
2. Per candidate ticker, compare views:
   - **AGREE-STRONG** (both same direction, both "strong") → tradeable, priority 1
   - **AGREE** (both same direction, mixed conviction) → tradeable, priority 2
   - **AGREE-NONE** (both "none") → log, no trade
   - **DISAGREE** (opposite directions, or one directional + one none) → no trade, logged
3. Take the highest-priority agreement (ties: better screener rank). Max ONE new position
   per session, ≤ 2 open, standard menu contract for that direction (Arm 2's selection),
   standard sizing/fills/ledger.
4. Write the decision file with
   `meta: {"claude_view": ..., "gemini_view": ..., "agreement": "AGREE-STRONG|AGREE|...",
   "all_comparisons": [...]}` — **log every comparison, including non-trades.** The
   agreement-rate time series is the arm's second product.
5. Append one line per ticker to `experiments/arms/arm10/agreement_log.jsonl`:
   `{date, session, ticker, claude, gemini, agreement}`.

## Exits

Standard `fast_clock.py`. (Do not require agreement to exit — exits are mechanical
league-wide.)

## Costs

1 Claude call + 1 Gemini call per session. If token budget tightens, degrade to open
sessions only, then to Mon/Wed/Fri — the agreement log stays useful at any frequency.

## Interpretation guide

- Compare Arm 10 vs Arm 2 (single-model, same harness): the difference is the value of
  requiring consensus. Expect fewer trades, higher win rate; the question is whether the
  passed-up trades were profitable (check: disagreement days vs subsequent moves in the
  agreement log — a weekend analysis question, not code to build now).
- If agreement rate is > 85%: the models aren't independent enough for consensus to mean
  anything (both reading the same headlines the same way) — note it in the postmortem.
- If one model's solo views (recoverable from the log) consistently beat the consensus:
  the other model is dead weight in the ensemble. Also a finding.

## Acceptance tests

1. Build prompt; verify one prompt file, no responses → merge exits cleanly saying which
   responses are missing.
2. Hand-write both responses agreeing (call, strong+lean) on the rank-1 ticker → merge
   opens a call position; agreement_log gains one AGREE line per candidate.
3. Hand-write disagreeing responses → no position; decision file `action: "pass"` with
   the disagreement in meta.
4. Run merge twice → second run is a no-op (idempotency: check whether a decision file
   for this date/session already exists).
