# Arm 2 — Menus + Checklists (the model-agnostic harness)

## Theory being tested

LLM directional judgment is fine — **the open-ended action space is what loses money.**
The historical system let the model pick any strike, any expiry, any size, and express
conviction as an uncalibrated float. Result: right-ish theses expressed through terrible
instruments (e.g. buying a 749 call with SPY at 744 into a sector rout, -87.8% same day).

Arm 2 shrinks the model's job to the one thing we want judgment on — direction and
whether to act — and moves everything else into code:
- **Contract selection** → code builds a menu of pre-vetted contracts; model picks A/B/C or PASS
- **Confidence** → model fills a boolean evidence checklist; code computes the score
- **Sizing, stops, exits** → code

This is also the reference LLM harness: Arms 8, 9, 10 reuse its prompt/response plumbing.

## Model assignment

**Gemini** (structured checklist prompts are exactly where model choice should matter
least — running this on the "other" provider is itself a test of model-agnosticism).

## Files to create

- `experiments/arm2_build_prompt.py` — generates the prompt file
- `experiments/arm2_apply.py` — parses the model's response, scores it, executes
- `experiments/arms/arm2/prompts/` — generated prompts and responses live here

## Step A — `arm2_build_prompt.py`

**Usage:** `python experiments/arm2_build_prompt.py --snapshot <path>`
**Output:** `experiments/arms/arm2/prompts/{date}_{session}_prompt.md`

Algorithm:
1. Load snapshot + screener output. Take the **top 4** tickers.
2. For each, build a **contract menu**: from the medium chain, the best call and best put
   with delta in [0.40,0.60] / [-0.60,-0.40], smallest spread, passing
   `fills.is_tradeable`. Label them. Skip tickers where no side has a tradeable contract.
3. Compute per ticker: 5-day return, sector-relative return (`rs_5d`), expected move
   (`pricing.expected_move_pct`), days to nearest event (`events.days_to_event`, "none"
   if no calendar entry), and include the 3 most recent headlines.
4. Write the prompt (template below), including current open positions from the arm's
   ledger with live marks.

**Prompt template (fill placeholders; keep the structure EXACTLY — the parser depends on it):**

```
You are a careful options analyst. Read the data and answer with ONE JSON object and
nothing else. You may recommend at most ONE new trade, or PASS on everything.
A PASS is always acceptable and is the correct answer when no setup is clearly strong.

== PORTFOLIO ==
{open positions with entry, mark, P&L%, or "none"}
{if 2 positions open: "PORTFOLIO FULL — you may only answer PASS."}

== MARKET ==
Date: {date}  Session: {session}  VIXY: {vixy}
SPY: {price} ({change_pct}%)  5-day: {spy_5d}%

== CANDIDATES ==

--- {TICKER} (screener rank {n}) ---
Price: {price} ({change_pct}%)   5-day: {r5}%   vs sector: {rs_5d}%
Expected move by {expiry}: +/-{em}%   Days to nearest known event: {days_or_none}
Recent headlines:
- {h1}
- {h2}
- {h3}
Menu:
  {TICKER}-CALL: {occ}  strike {K}  delta {d}  bid {b} ask {a}  (cost/contract ${mid*100})
  {TICKER}-PUT:  {occ}  strike {K}  delta {d}  bid {b} ask {a}  (cost/contract ${mid*100})

{...repeat per candidate...}

== YOUR ANSWER ==
Return exactly this JSON shape:
{
  "pick": "<TICKER>-CALL" | "<TICKER>-PUT" | "PASS",
  "checklist": {
    "specific_catalyst": true/false,      // a NAMED event/news item, not "momentum"
    "catalyst_description": "<one line, or empty>",
    "trend_alignment": true/false,        // 5-day trend agrees with the direction
    "sector_confirmation": true/false,    // sector-relative move agrees
    "move_exceeds_expected": true/false,  // your thesis implies a move BIGGER than the expected move shown
    "no_imminent_binary": true/false      // no earnings/CPI/FOMC within 3 days that makes this a gamble
  },
  "thesis": "<two sentences max>"
}
```

## Step B — the model answers

The prompt file is given to Gemini in a scheduled session; the response is saved as
`experiments/arms/arm2/prompts/{date}_{session}_response.json`. (The runbook for the
scheduled session: "Read the newest `*_prompt.md` in `experiments/arms/arm2/prompts/`
that has no matching `_response.json`. Answer it. Write ONLY the JSON to the matching
`_response.json` path.")

## Step C — `arm2_apply.py`

**Usage:** `python experiments/arm2_apply.py --snapshot <path>`
Finds the newest response file, then:

1. Parse the JSON (strip markdown fences if present — models add them).
2. If `pick == "PASS"` → log decision `action: "pass"` and stop.
3. **Score the checklist IN CODE** (never trust a model's self-score):
   `score = 2*specific_catalyst + 1*trend_alignment + 1*sector_confirmation + 2*move_exceeds_expected + 1*no_imminent_binary`  (max 7)
4. **Gate:** trade only if `score >= 5` AND `specific_catalyst == true`. Otherwise log
   `action: "gated", meta: {"score": score}` — this is the calibration-free confidence
   threshold.
5. Map the pick back to the menu's OCC (the builder must save the menu as
   `{date}_{session}_menu.json` for this). Re-verify tradeability against the snapshot.
6. Size: `qty = max(1, int(2500 / (mid*100)))`, cost ≤ $5,000, qty ≤ 5.
7. Fill via `fills.fill_price(..., 'buy')`, book via `ledger.open_position`, write the
   decision file (standard schema, `model: "gemini"`, `meta` = full checklist + score).

## Exits

`fast_clock.py` owns all exits, same as Arm 1. (Deliberate: Arms 1 and 2 differ ONLY in
who picks direction. That's the controlled variable.)

## Acceptance test

1. Build a prompt from a frozen snapshot; verify menu contracts all pass `is_tradeable`.
2. Hand-write a fake response picking a call with 6/7 checklist score; `arm2_apply.py`
   opens the position.
3. Fake response with score 3 → gated, no position, decision file says `gated`.
4. Fake response with markdown fences around the JSON → still parses.
