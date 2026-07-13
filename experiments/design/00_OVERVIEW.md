# The League — Experiment Design Overview

## What this is

A 7-arm side-by-side experiment to find out **which decision architecture produces the best options-trade selection**. The existing system (see repo root `CLAUDE.md`) lost money not because of bad data or bad execution, but because of poor trade selection: 38% win rate, losses concentrated in low-conviction "narrative" trades, wins concentrated in event-driven trades (MU/AVGO/CDNS earnings momentum).

Each arm is a different theory of how to fix selection. All arms:
- Read the **same frozen data snapshot** per session (no data advantage)
- Trade a **virtual book** with simulated fills (except Arm 0, which trades the real Alpaca paper account)
- Are scored on the **same scoreboard** with the same metrics
- Run on a fixed model assignment (Claude Pro or Gemini Plus — no API access, sessions are run via scheduled Claude Code / Gemini CLI sessions)

After 6–8 weeks, the arm that leads on expectancy AND drawdown (minimum 15 closed trades) gets promoted to the real paper account.

## The seven arms

| Arm | Name | One-line theory | Model | LLM cost/day |
|---|---|---|---|---|
| 0 | Control | The current system, unchanged (diet universe) | Claude | ~16 agent calls |
| 1 | Coin-Flip | Discipline alone beats the current system — direction is random, harness is strict | none (pure code) | 0 |
| 2 | Menus | LLM judgment is fine; the open-ended action space is the problem. Constrain everything. | Gemini | 2 |
| 7 | Mirror | The control has *anti*-alpha — fade every trade it makes | none (pure code) | 0 |
| 8 | Sniper's Ledger | Only trade near events, only express graded beliefs | Claude | 1–2 + weekend |
| 9 | Time Traveler | Force the model to confront historical base rates before entry | Gemini | 2 |
| 10 | Two Rooms | Two different models must independently agree, else no trade | Claude + Gemini | 1 + 1 |

Why this set: it is a **factorial ladder**, not seven random strategies.
- 0 vs 1 vs 2 isolates *harness vs judgment* (if 1 beats 0, LLM stock-picking added nothing; if 2 beats 1, constrained LLM judgment has alpha)
- 2 vs 8 isolates *event gating + persistent memory*
- 2 vs 9 isolates *quantitative grounding*
- 10 measures *cross-model agreement* as a signal
- 7 brackets the control from below (is 38% win rate reliably bad?)

## Directory layout (create all of this)

```
experiments/
  design/                 ← these spec files
  snapshots/              ← frozen per-session market data (JSON)
  arms/
    arm0/  arm1/  arm2/  arm7/  arm8/  arm9/  arm10/
      ledger.json         ← each arm's virtual book
      decisions/          ← one JSON file per decision, named {date}_{session}_{ticker}.json
      prompts/            ← (LLM arms only) generated prompt files awaiting a model
  calendar.json           ← earnings/macro event dates (manually maintained weekly)
  freeze_snapshot.py      ← Step 0 of every session: freeze the market
  screener.py             ← ranks tickers by "interestingness", outputs top-N
  pricing.py              ← Black-Scholes: mark positions, settle expiries
  fills.py                ← simulated fill rules
  ledger.py               ← virtual book API (open/close/mark/settle)
  fast_clock.py           ← code-only position management: stops, TPs, expiry (run midday + close)
  scoreboard.py           ← reads all ledgers, writes SCOREBOARD.md
  SCOREBOARD.md           ← auto-generated weekly standings
```

## Daily schedule

| Time (ET) | What runs | Tokens |
|---|---|---|
| 9:31 AM | `freeze_snapshot.py open` → `screener.py` → Arm 0 session (existing runbook) → Arms 1, 7 (code) → generate prompts for Arms 2, 8, 9, 10 → run each LLM arm's session | ~20 Claude calls, ~3 Gemini |
| 12:30 PM | `fast_clock.py` — marks all 7 books, fires stops/TPs, settles expiries. **Zero LLM.** | 0 |
| 3:50 PM | `freeze_snapshot.py close` → `fast_clock.py` → close-session decisions (same pattern as open, but arms lean toward exits) | same as open |
| Sat 10 AM | Weekend slow clock: settle Arm 8 beliefs, compute Brier scores, refresh `calendar.json`, run `scoreboard.py` | ~2 Claude calls |

## Scoring (pre-registered — do not change after trading starts)

`scoreboard.py` computes per arm:
1. **Expectancy per trade** = mean(realized P&L per closed trade). Primary metric.
2. **Max drawdown** of the equity curve. Secondary metric.
3. Win rate, trade count, avg win, avg loss.
4. Brier score (Arm 8 only) on settled beliefs.
5. Model-tag splits (Arm 10: agreement rate between rooms).

**Promotion rule:** an arm may replace Arm 0 on the real paper account only when it (a) has ≥15 closed trades, (b) leads Arm 0 on expectancy, and (c) does not have a worse max drawdown than Arm 0.

**Culling rule (week 4):** the bottom two arms by expectancy (min 8 closed trades; arms with fewer are exempt) stop trading. Write a post-mortem paragraph into `experiments/design/POSTMORTEMS.md` explaining the failure; surviving LLM arms get that paragraph appended to their prompts.

## Unifying rules (every arm obeys these — enforced in code, never only in prose)

1. Virtual books start with **$100,000 cash** each.
2. Max **2 open positions** per arm at any time (Arm 0 keeps its existing caps).
3. Per-position cost cap: **$5,000** (premium × 100 × qty).
4. Hard stop-loss: **-30%** on mark, enforced by `fast_clock.py`.
5. Take-profit: **+40%** on mark, enforced by `fast_clock.py`.
6. Forced exit when **DTE ≤ 1** (virtual books can't exercise).
7. Only contracts with **spread/mid ≤ 12%** and **bid ≥ $0.20** are tradeable (enforced in `fills.py` — an order for anything else is rejected and logged).
8. All fills are simulated per `fills.py` — no arm ever calls the Alpaca order API except Arm 0.
9. Every decision (including PASS/hold) is written to `arms/<arm>/decisions/` as JSON with fields: `{arm, date, session, model, ticker, action, direction, occ, qty, rationale, meta}`.

## Model-agnosticism principles (bake into every LLM arm)

- **No free-floating confidence numbers.** Models fill checklists; code computes scores.
- **Multiple choice, not open-ended.** Models pick from pre-built contract menus (A/B/C/PASS), never invent strikes.
- **All rules in code.** Prompts describe the task; `fills.py`/`ledger.py`/`fast_clock.py` enforce constraints.
- Prompts must be plain structured text a human could answer — if a competent human reading the prompt couldn't make the decision, the prompt is underspecified. Fix the prompt, not the model.

## Build order (implement in this exact sequence; each step has acceptance tests in its spec file)

1. `01_FOUNDATION.md` — snapshot freezer, screener, pricing, fills, ledger, fast clock, scoreboard, calendar. **Everything else depends on this.**
2. `ARM1_COINFLIP.md` and `ARM7_MIRROR.md` — pure code, zero prompting. Building these first validates the entire foundation end-to-end.
3. `ARM0_CONTROL.md` — smallest change (universe diet + decision export).
4. `ARM2_MENUS.md` — the reference LLM harness; Arms 8/9/10 reuse its patterns.
5. `ARM9_TIME_TRAVELER.md`, `ARM10_TWO_ROOMS.md`.
6. `ARM8_SNIPERS_LEDGER.md` — most complex, do last.

## Ground rules for the implementing model

- Do NOT modify any file outside `experiments/` except where a spec explicitly says so (Arm 0 spec touches `.env` and `step3.py` lightly).
- Do NOT install new packages without checking: `pandas`, `pytz`, `alpaca-py` are already available. Black-Scholes is hand-rolled in `pricing.py` (spec included) — no scipy needed.
- Windows environment: use `python` (never `python3`), and scripts must not print non-ASCII box characters (plain ASCII output only — Unicode breaks PowerShell pipes).
- Every script must be runnable standalone: `python experiments/<script>.py --help` should work.
- When a spec gives a JSON schema, match field names exactly. Other arms read these files.
- After building each component, run its acceptance test from the spec before moving on.
