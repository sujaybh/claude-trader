# Arm 9 — Time Traveler (base-rate confrontation)

## Theory being tested

LLMs reason from narrative; markets pay for statistics. The historical system repeatedly
took setups that FELT compelling ("failed gap-up", "oversold bounce") without knowing that
the same setup had fired before and lost. Arm 9 forces the confrontation: **before any
entry, code replays the current setup's signature against every accumulated snapshot and
reports the base rate.** The model must explicitly argue against an unfavorable base rate
to trade — and its argument gets logged, so over time you learn whether "this time is
different" reasoning ever earns its keep.

The arm gets smarter every single day the league runs, because the snapshot archive grows.
It is weak in week 1 (tiny history) and strong by week 6. Do not judge it early.

## Model assignment

**Gemini** (the prompt is a data table + a constrained question — structured, not
judgment-heavy).

## Files to create

- `experiments/baserates.py` — the replay engine (also used standalone)
- `experiments/arm9_build_prompt.py` / `experiments/arm9_apply.py` — the usual pair
  (reuse Arm 2's menu builder and apply plumbing — import, don't copy)

## `baserates.py` — the replay engine

### Setup signature

A setup is the tuple of coarse-bucketed features (buckets are deliberately coarse so
matches accumulate quickly):

```python
def signature(row: dict, vixy: float) -> str:
    """row is a screener row. Returns e.g. 'RS+|MOVE_BIG|VIX_NORM|KINK_NO'"""
    rs   = 'RS+' if row['rs_5d'] > 0.01 else 'RS-' if row['rs_5d'] < -0.01 else 'RS0'
    move = 'MOVE_BIG' if row['abs_move'] > 2.0 else 'MOVE_SMALL'
    vix  = 'VIX_HIGH' if vixy > 25 else 'VIX_NORM'
    kink = 'KINK_YES' if row['iv_kink'] > 0.10 else 'KINK_NO'
    return '|'.join([rs, move, vix, kink])
```

### Replay

```python
def replay(sig: str, direction: str, horizon_days: int = 5) -> dict:
    """Scan ALL files in experiments/snapshots/*_open.json (oldest to newest).
    For each historical date where any ticker matched `sig`:
      entry_price  = that ticker's price on the matched date
      exit_price   = same ticker's price in the first snapshot >= horizon_days later
      simulated return = (exit-entry)/entry, sign-flipped for puts
    Returns {"sig": sig, "n": <matches with a resolvable exit>,
             "wins": <count return > +1%>, "losses": <count return < -1%>,
             "flat": <rest>, "avg_return_pct": ..., "examples": [up to 3 dicts]}"""
```

Notes for the implementer:
- This is underlying-price replay, not options replay (options history isn't stored at
  matching strikes). A +1% underlying move over 5 days ≈ a winning ~0.5-delta options
  trade; the ±1% win/loss bands encode that.
- Cache per-day screener features: if `{date}_open_screen.json` exists, reuse it instead
  of recomputing from the snapshot.
- With < 3 matches, return the result anyway with `"n"` small — the prompt states it.

## Session flow (open sessions)

### `arm9_build_prompt.py --snapshot <path>`

1. Screener top 4 → contract menus (Arm 2's builder).
2. For each candidate, compute the signature and run `replay(sig, 'call')` and
   `replay(sig, 'put')`.
3. Prompt = Arm 2's template PLUS a base-rate block per candidate:

```
== HISTORY (mechanical replay of this exact setup signature) ==
{TICKER} setup signature: RS-|MOVE_BIG|VIX_NORM|KINK_NO
  As a CALL over next 5 sessions: fired {n}x -> {wins}W/{losses}L/{flat}F, avg {avg}%
  As a PUT  over next 5 sessions: fired {n}x -> {wins}W/{losses}L/{flat}F, avg {avg}%
  (History depth: {total_snapshot_days} trading days. Small n = weak evidence.)
```

4. The answer JSON = Arm 2's checklist schema PLUS two required fields:

```
"base_rate_agrees": true/false,   // the direction you picked has a favorable base rate (>50% wins of decided outcomes, n>=5)
"override_argument": "<if base_rate_agrees is false: ONE sentence naming the specific
                       fact that makes this instance different. Empty otherwise.>"
```

### `arm9_apply.py`

Arm 2's apply logic (code-computed checklist score, gate ≥ 5, standard sizing/fills) with
one addition:
- If `base_rate_agrees == false`, require checklist score ≥ 6 (instead of 5) AND a
  non-empty `override_argument`. Log the override argument prominently in the decision
  file's meta — the weekend review reads these.
- Decision meta must include the full replay results (`meta.base_rates`), so later
  analysis can ask "how did override trades do vs base-rate-aligned trades?" **That
  comparison is this arm's entire scientific payload.**

## Exits

Standard `fast_clock.py`. No exceptions.

## Bootstrap problem (week 1–2)

With < 10 snapshot days, nearly every replay returns n=0–2. That's fine: the prompt says
so, `base_rate_agrees` defaults to true when `n < 5` (no evidence = no objection), and
the arm behaves like Arm 2 until history accumulates. Optionally: if the repo's
`journal/logs/` history is intact, a one-time script can synthesize pseudo-snapshots
from old data — but this is a nice-to-have, NOT required. Do not build it first.

## Acceptance tests

1. `python experiments/baserates.py --sig "RS-|MOVE_BIG|VIX_NORM|KINK_NO" --direction put`
   runs against whatever snapshots exist and prints a result dict without crashing (n may be 0).
2. Prompt for a frozen snapshot contains a HISTORY block for every candidate.
3. Fake response with `base_rate_agrees: false`, empty override → gated (no trade).
4. Same but with an override sentence and score 6 → trade executes; decision meta
   contains both the replay dict and the override text.
