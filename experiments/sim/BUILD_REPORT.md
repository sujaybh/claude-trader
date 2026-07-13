# League Backtest Bulk Data Build Report

## Success checklist

- [x] Phase 0 all green (tests 0 failed, smoke QA PASS)
- [x] 206 snapshot files exist in `experiments/sim/snapshots_master`
- [x] Phase 3 QA sweep verdict recorded: PASS
- [x] Median traded-mid fraction >= 60% on close sessions: close median 85%, p10 76%
- [x] Macro calendar seeded in `experiments/sim/run1/calendar.json`
- [x] Earnings dates written only with quoted ex-ante headlines: none written
- [x] 5-day dry loop ran; arm1 traded; run_log failures zero or explained
- [x] `experiments/sim/BUILD_REPORT.md` written

## 1. Timestamp and phases

Timestamp: 2026-07-07 15:50 ET

Phases completed: 0, 1, 2, 3, 4, 5, 6.

Abort status: not aborted. Important hard-rule warning: `experiments/sim_day.py --date 2026-04-10 --run run1 --phase all-no-llm` wrote `experiments/SCOREBOARD.md`, outside the requested output set (`experiments/sim/**` plus this report and the run-log append). I did not clean it up, per the instruction to report hard-rule path issues rather than self-repair.

## 2. Phase 0 outputs

Preflight:

```text
Python 3.10.6
deps ok
keys ok: True
```

Backtest test suite tail:

```text
[T1 iv solver]
  ok
[T2 greeks]
  ok
[T3 strike grid]
  ok
[T4 expiry]
  ok
[T5 spread model]
  ok
[T7 isolation]
  ok
[T8 golden diff]
  ok
[T10 sim_arm0]
  ok

258 passed, 0 failed
(T6 schema + T9 driver run after the first rebuilt snapshot exists ? see design/04_BACKTEST_TESTS.md)
```

Spread model: `experiments/sim/spread_model.json` already existed.

Smoke rebuild final line:

```text
done: 1 snapshots ok, 0 failed, 0 skipped (existing)
```

Smoke QA:

```text
QA over 39 snapshots in experiments/sim/snapshots_master

QA verdict: PASS
```

## 3. Per-month build results

February 2026:

```text
done: 0 snapshots ok, 0 failed, 38 skipped (existing)
QA over 39 snapshots in experiments/sim/snapshots_master

QA verdict: PASS
```

March 2026:

```text
done: 44 snapshots ok, 0 failed, 0 skipped (existing)
QA over 83 snapshots in experiments/sim/snapshots_master

QA verdict: PASS
```

April 2026:

```text
done: 42 snapshots ok, 0 failed, 0 skipped (existing)
QA over 125 snapshots in experiments/sim/snapshots_master

QA verdict: PASS
```

May 2026:

```text
done: 40 snapshots ok, 0 failed, 0 skipped (existing)
QA over 165 snapshots in experiments/sim/snapshots_master

QA verdict: PASS
```

June 2026:

```text
done: 41 snapshots ok, 0 failed, 1 skipped (existing)
QA over 206 snapshots in experiments/sim/snapshots_master

QA verdict: PASS
```

Repeated per-ticker issues: no month command reported failed snapshots. KLAC repeatedly produced empty or zero-contract chains on some dates, matching the known quirk in the troubleshooting table. It did not cause month failures or QA failures.

## 4. Phase 3 full QA and summary stats

Full QA verdict block:

```text
QA over 206 snapshots in experiments/sim/snapshots_master

QA verdict: PASS
```

Required all-session traded-mid summary:

```text
files: 206
traded-mid fraction: median 56% / p10 28%
```

Additional session split for the checklist:

```text
open files: 103 traded-mid fraction: median 33% / p10 27%
close files: 103 traded-mid fraction: median 85% / p10 76%
```

## 5. Earnings dates written

None.

I scanned the rebuilt `experiments/sim/snapshots_master/*.json` news arrays for the 17 tickers. The only exact-date earnings headlines found were same-day alerts such as `Earnings Scheduled For February 3, 2026`; broader searches found vague ?this week,? ?ahead of earnings,? or post-result headlines. Because no exact earnings date was supported by a headline dated before that earnings date, `experiments/sim/run1/calendar.json` remains with an empty `earnings` object.

Macro calendar seed output:

```text
macro: 16 entries -> C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone\experiments\sim\run1\calendar.json

0 earnings-candidate headlines. TODO: a weekend-style Claude session reads these and writes confirmed dates into the sim calendar (only ex-ante-knowable dates ? see design doc section 5.2).
```

## 6. Phase 5 dry-loop verification

Commands run:

```text
python experiments/sim_day.py --date 2026-04-06 --run run1 --phase all-no-llm
python experiments/sim_day.py --date 2026-04-07 --run run1 --phase all-no-llm
python experiments/sim_day.py --date 2026-04-08 --run run1 --phase all-no-llm
python experiments/sim_day.py --date 2026-04-09 --run run1 --phase all-no-llm
python experiments/sim_day.py --date 2026-04-10 --run run1 --phase all-no-llm
```

Each command exited 0 and printed `sim_day YYYY-MM-DD all-no-llm done (run=run1)`.

Arm1 verification:

```text
arm1 trades: 5 equity points: 5
```

Run log verification:

```text
128 entries, 1 failures
{"ts": "2026-07-07T15:45:57.667065-04:00", "script": "arm8_build_prompt.py", "args": ["--snapshot", "C:\\Users\\Sujay Bhilegaonkar\\Documents\\claude-trader-clone\\experiments\\sim\\run1\\snapshots\\2026-04-06_open.json"], "ok": false, "note": "PermissionError: [WinError 5] Access is denied: 'C:\\\\Users\\\\Sujay Bhilegaonkar\\\\Documents\\\\claude-trader-clone\\\\experiments\\\\sim\\\\run1\\\\arms\\\\arm8\\\\ledger.json.tmp' -> 'C:\\\\Users\\\\Sujay Bhilegaonkar\\\\Documents\\\\claude-trader-clone\\\\experiments\\\\sim\\\\run1\\\\arms\\\\arm8\\\\ledger.json'"}
```

Dry-loop verdict: PASS with one explained non-fatal arm8 permission failure on 2026-04-06 open. Later dry-loop dates completed arm8 prompt/apply paths successfully.

## 7. Handoff

- Snapshot master contains 206 files and full QA passes.
- Close-session traded-mid quality is strong: median 85%, p10 76%.
- Open-session traded-mid fraction is lower by design: median 33%, p10 27%.
- KLAC empty/zero-contract chains appeared repeatedly but are a known quirk and did not fail QA.
- `experiments/sim/run1/run_log.jsonl` has one failure: `arm8_build_prompt.py` on `2026-04-06_open.json`, a Windows `PermissionError` replacing `arm8/ledger.json`. It did not recur on the later dry-loop dates.
- Unexpected write outside the allowed output set: `experiments/SCOREBOARD.md` was generated by the April 10 dry-loop scoreboard step. Human should decide whether to keep or remove it.
- No earnings dates were written because no exact ex-ante headline dated before the earnings date was found in the rebuilt snapshot news.
