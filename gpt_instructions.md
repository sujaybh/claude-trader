# GPT AGENT INSTRUCTIONS — League backtest bulk data build

You are an autonomous agent (GPT / Codex CLI) working in this repository:
`C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone`

Your job is to build the **historical snapshot dataset** for the League backtest
("the Time Machine"), verify it, and leave a written report. This is a pure-code,
data-engineering task: **you make zero trading decisions and place zero orders.**
Design background (read only if a step confuses you — not required):
`experiments/design/03_BACKTEST.md` and `experiments/design/04_BACKTEST_TESTS.md`.

No human is watching. Do not ask for confirmation. Work through the phases in order,
log problems, keep going, and finish with the report in Phase 6.

---

## HARD RULES — violating any of these ruins a live trading experiment

1. **NEVER write to these paths** (they belong to the live League):
   - `experiments/snapshots/` (live frozen snapshots)
   - `experiments/arms/` (live arm ledgers and decisions)
   - `state/` (real-account portfolio state)
   - `journal/`
   - `.env`
   - `experiments/calendar.json` (live calendar)
   Your output directories are ONLY `experiments/sim/**` and the report file.
2. **NEVER run** `step3.py`, `step1.py`, `main.py`, `experiments/freeze_snapshot.py`,
   or anything that could place an Alpaca order. The only Alpaca access you make is
   read-only historical DATA, and only through the scripts named below.
3. **Do not edit any Python file.** If a script errors, record the error verbatim in
   the report and move on (or retry per the troubleshooting table). Code fixes are a
   human decision.
4. **No web browsing, no external data sources.** Everything comes from the repo's
   scripts hitting Alpaca's historical API with the keys already in `.env`.
   In particular: never inject your own knowledge of 2026 market events into
   anything you write — the backtest's validity depends on data arriving only
   through the snapshot pipeline (lookahead hygiene).
5. Do not `git commit`, push, or create branches.

## Environment facts

- Windows 10. Use `python` (never `python3`). Every command below is run from the
  repo root. If your shell starts elsewhere:
  `cd "C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone"` first.
- Set `PYTHONIOENCODING=utf-8` in your shell session before running anything
  (PowerShell: `$env:PYTHONIOENCODING = "utf-8"`; bash: `export PYTHONIOENCODING=utf-8`).
- Scripts print plain ASCII and exit 0 for "nothing to do"; non-zero means a real error.
- Every script appends a JSON line to `experiments/run_log.jsonl` — that file is the
  audit trail; you'll scan it in Phase 6.
- Long commands: the bulk build makes many API calls. Alpaca free tier allows
  ~200 requests/min; the `--throttle 0.3` argument below keeps you under it.
  A full session snapshot takes ~30–90 seconds; a window of ~40 trading days x 2
  sessions ≈ 1–3 hours. Run them in the foreground and wait.

---

## Phase 0 — Preflight (5 minutes; abort the whole task if any check fails)

Run each; all must succeed:

```
python --version
python -c "import alpaca, pandas, pytz; print('deps ok')"
python -c "from config import Config; c=Config.from_env(); print('keys ok:', bool(c.alpaca_api_key and c.alpaca_secret_key))"
python experiments/test_backtest.py
```

- `test_backtest.py` must end `... 0 failed`. If it doesn't, STOP — write the report
  (Phase 6) with the failure output and do nothing else.
- Confirm the spread model exists: `experiments/sim/spread_model.json`.
  If missing, create it: `python experiments/spread_model.py fit`
- Create the output dir if needed (PowerShell):
  `New-Item -ItemType Directory -Force experiments\sim\snapshots_master`

Connectivity smoke test (one real rebuild, ~60s):

```
python experiments/rebuild_snapshot.py --date 2026-06-15 --session close --out-dir experiments/sim/snapshots_master --throttle 0.3
python experiments/qa_snapshots.py --dir experiments/sim/snapshots_master
```

QA must print `PASS`. If it fails with an API/auth error, STOP and report.

## Phase 1 — Warm-up window build (Feb 2 → Mar 31, 2026)

Purpose: Arm 9's base-rate archive and Arm 8's settlement history. Snapshots only —
no decisions are made on these dates.

Run one calendar month at a time (smaller blast radius per failure). The
`--skip-existing` flag makes every command safe to re-run after any interruption —
when in doubt, just run the same command again.

```
python experiments/rebuild_snapshot.py --range 2026-02-02:2026-02-28 --sessions open,close --out-dir experiments/sim/snapshots_master --throttle 0.3 --skip-existing
python experiments/rebuild_snapshot.py --range 2026-03-02:2026-03-31 --sessions open,close --out-dir experiments/sim/snapshots_master --throttle 0.3 --skip-existing
```

Notes:
- Weekends and 2026 US market holidays are skipped automatically.
- Per-ticker chain failures print inline and are tolerated (KLAC is a known
  problem child). A day only counts as FAILED if the command reports it in its
  final `done: X ok, Y failed` line.
- If a run dies mid-month (network, sleep, crash): re-run the same command;
  `--skip-existing` resumes where it left off.
- After each month, spot-verify:
  `python experiments/qa_snapshots.py --dir experiments/sim/snapshots_master --expect-range 2026-02-02:2026-02-28`
  (adjust the range to the month you just built). Record the verdict.
  A few PROBLEM lines on low-liquidity days are acceptable — record them; a
  majority of days failing is not — stop and report.

## Phase 2 — Scored window build (Apr 1 → Jun 30, 2026)

Same procedure, month by month:

```
python experiments/rebuild_snapshot.py --range 2026-04-01:2026-04-30 --sessions open,close --out-dir experiments/sim/snapshots_master --throttle 0.3 --skip-existing
python experiments/rebuild_snapshot.py --range 2026-05-01:2026-05-29 --sessions open,close --out-dir experiments/sim/snapshots_master --throttle 0.3 --skip-existing
python experiments/rebuild_snapshot.py --range 2026-06-01:2026-06-30 --sessions open,close --out-dir experiments/sim/snapshots_master --throttle 0.3 --skip-existing
```

QA after each month as in Phase 1.

## Phase 3 — Full QA sweep

```
python experiments/qa_snapshots.py --dir experiments/sim/snapshots_master --expect-range 2026-02-02:2026-06-30
```

Copy the complete verdict block into your report. Then compute the summary stats the
report needs (safe, read-only):

```
python -c "import json,glob,statistics; fs=sorted(glob.glob('experiments/sim/snapshots_master/*_*.json')); tr=[]; import os
for f in fs:
    m=json.load(open(f)).get('meta',{}); s={k[8:]:v for k,v in m.items() if k.startswith('mid_src_')}; t=sum(s.values())
    tr.append(s.get('traded',0)/t if t else 0)
print('files:',len(fs)); print('traded-mid fraction: median %.0f%% / p10 %.0f%%' % (100*statistics.median(tr), 100*sorted(tr)[max(0,len(tr)//10)]))"
```

## Phase 4 — Macro calendar seed + earnings-date candidates

The sim runs need a calendar. Set up a sim run directory and seed the macro dates
(these are hardcoded, pre-registered, ex-ante-public dates — you add nothing):

PowerShell:
```
$env:LEAGUE_DATA_DIR = "C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone\experiments\sim\run1"
python experiments/backfill_calendar.py --run run1 --apply-macro
```

The same command also prints earnings-candidate headlines found in run1's snapshots —
run1 has no snapshots yet, so that part will print 0 hits. That's fine.

**Earnings extraction (your one judgment task, strict rules):**
For each of the 17 tickers (SPY SOXX SMH NVDA AMD AVGO TSM QCOM MU AMAT LRCX INTC
MRVL ARM KLAC CDNS ON), scan the news arrays inside
`experiments/sim/snapshots_master/*.json` for headlines that ANNOUNCE an upcoming
earnings date (e.g. "X to report Q1 results on April 29"). Rules:
- A date may only be written if a headline **dated before it** states it. Never use
  your own knowledge of when a company reported. Never infer from "X beats
  estimates" headlines (that's after the fact — useless and dangerous).
- Write confident dates into
  `experiments/sim/run1/calendar.json` under `"earnings": {"TICKER": "YYYY-MM-DD", ...}`
  — matching the shape already in that file. Leave unknown tickers absent.
- In the report, list every earnings date you wrote and the headline (verbatim) that
  justified it. If you found none you were confident in, write none — an empty
  earnings calendar is correct behavior, not a failure.

## Phase 5 — Dry-loop verification (V5 gate, zero LLM cost)

Prove the day-driver machinery works end to end on one week of real rebuilt data,
inside the isolated run1 tree (with `LEAGUE_DATA_DIR` still set from Phase 4 —
set it again if you opened a new shell):

```
python experiments/sim_day.py --date 2026-04-06 --run run1 --phase all-no-llm
python experiments/sim_day.py --date 2026-04-07 --run run1 --phase all-no-llm
python experiments/sim_day.py --date 2026-04-08 --run run1 --phase all-no-llm
python experiments/sim_day.py --date 2026-04-09 --run run1 --phase all-no-llm
python experiments/sim_day.py --date 2026-04-10 --run run1 --phase all-no-llm
```

Then verify, and paste the output of each into the report:

```
python -c "import json; led=json.load(open('experiments/sim/run1/arms/arm1/ledger.json')); print('arm1 trades:', len(led['closed'])+len(led['positions']), 'equity points:', len(led['equity_curve']))"
python -c "import json,sys; L=[json.loads(l) for l in open('experiments/sim/run1/run_log.jsonl')]; bad=[e for e in L if not e['ok']]; print(len(L),'entries,',len(bad),'failures'); [print(json.dumps(b)) for b in bad]"
```

Expected: arm1 has >= 1 trade (coin-flip trades most days unless every contract is
untradeable), an equity point per session, and zero (or explained) run_log failures.
Arms 2/8/9/10 auto-PASS in this mode; arm0 auto-holds — that is correct.
If `sim_day.py` errors on a specific date, note it, try the next date, and report
the pattern. Do NOT edit code.

## Phase 6 — Report (always write this, even on abort)

Write `experiments/sim/BUILD_REPORT.md` containing, in order:
1. Timestamp, and which phases completed / aborted.
2. Phase 0 outputs (test suite tail, smoke-test QA verdict).
3. Per-month build results: the final `done: X ok, Y failed, Z skipped` line of every
   rebuild command, plus any per-ticker errors that repeated more than twice.
4. The full Phase 3 QA verdict block + the traded-mid-fraction summary.
5. Earnings dates written (ticker, date, justifying headline) — or "none".
6. Phase 5 outputs and verdict.
7. A short "handoff" section: anything a human should look at before the LLM-arm
   backtest starts (repeated failures, low-traded-fraction dates, missing days).
8. Append one line to `experiments/run_log.jsonl` via:
   `python -c "import sys; sys.path.insert(0,'experiments'); import common; common.log_run('gpt_bulk_build', [], True, 'BUILD_REPORT.md written')"`
   (set the third argument to `False` if any phase aborted).

## Troubleshooting

| Symptom | Action |
|---|---|
| Open snapshots show low traded-mid fraction (20-45%) | EXPECTED, not a failure: at a 9:31 cutoff most contracts have not printed yet today, so mids are legitimately 'derived' (yesterday's IV repriced at today's underlying). `qa_snapshots.py` applies per-session thresholds (open >= 15%, close >= 60%); trust its verdict, not your intuition. |
| HTTP 429 / rate limit errors | Raise `--throttle` to 1.0 and re-run the same command with `--skip-existing`. |
| `no daily bars` for one ticker on one day | Tolerated — the script skips that ticker and continues. Only report if the same ticker fails 3+ days in a row. |
| KLAC chains empty / 0 contracts | Known quirk. Ignore. |
| `contracts endpoint` exceptions | The script falls back to a bars probe automatically. Only report if a whole day yields zero contracts across ALL tickers. |
| UnicodeEncodeError | You forgot `PYTHONIOENCODING=utf-8`. Set it, re-run. |
| Command killed / machine slept mid-run | Re-run the same command with `--skip-existing`. |
| `test_backtest.py` failures in Phase 0 | STOP everything. Report and exit. |
| Anything writing to a HARD-RULES path | You made a mistake. Stop, note it in the report, do not attempt cleanup yourself. |

## Success criteria (paste this checklist, ticked, at the top of the report)

- [ ] Phase 0 all green (tests 0 failed, smoke QA PASS)
- [ ] ~206 snapshot files exist in `experiments/sim/snapshots_master`
      (2 per trading day, 2026-02-02 → 2026-06-30, minus holidays)
- [ ] Phase 3 QA sweep verdict recorded (PASS, or every PROBLEM line listed)
- [ ] Median traded-mid fraction >= 60% on close sessions (open sessions are
      derived-dominated by design; their floor is 15%)
- [ ] Macro calendar seeded in `experiments/sim/run1/calendar.json`
- [ ] Earnings dates written only with quoted ex-ante headlines (or none)
- [ ] 5-day dry loop ran; arm1 traded; run_log failures zero or explained
- [ ] `experiments/sim/BUILD_REPORT.md` written
