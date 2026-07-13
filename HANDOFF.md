# Handoff — investor-claude + The League + The Time Machine backtest

**Date:** 2026-07-08 (Wednesday) — **updated PM** — **day loop completed 2026-07-09 00:42 ET**

> **✅ UPDATE (2026-07-09 00:42): the backtest scored-window day loop is DONE.**
> All 62/62 trading days (2026-04-01 → 2026-06-30) complete, 0 `run_log` failures.
> Codex/GPT-5.5 quota ran out 2026-07-08 PM; the remaining ~29 days (2026-05-29
> close through 2026-06-30) were driven entirely by Claude (Sonnet) subagents per
> user directive. Final scoreboard for `run2`: arm0 97 trades 34% win $-15,443 |
> arm1 55 trades 47% win $+15,703 | arm2 2 trades 50% win $+1,893 | arm7 35 trades
> 60% win $+16,097 | arm8 0 trades (never found a named-event window in this
> window) | arm9 10 trades 20% win $-4,470 | arm10 22 trades 50% win $+3,956
> (claude+claude throughout — Codex ran out before any Arm-10 room-B day flipped
> to gpt). Full narrative: `experiments/sim/DAYLOOP_PROGRESS.md` (read this first
> for the day-by-day log). **What's left is unchanged from §0's original list
> below** — `sim_report.py` finishing touches, POSTMORTEMS.md write-up, honest
> model-tag cleanup. See §0 for the historical build narrative.

**Where things stand:** The League is live-trading (started Mon 2026-07-06). The
historical backtest ("Time Machine") has its **data layer built and QA-passed** —
206 snapshots covering Feb 2 → Jun 30 2026, and the scored-window day loop
**(the actual experiment) is now complete** — see the update banner above. Read
`CLAUDE.md` for the model-routing rules before touching any of this.

> **UPDATE (2026-07-09 PM): run2 analyzed; arm1b built + winning; Stage-0 forward
> test wired.** Full postmortem in `experiments/design/POSTMORTEMS.md`. Key results:
> only arm1/arm7 beat arm0 with CI clear of zero, but **new arm1b (trend harness) is
> the lead candidate — sim +$635/trade, absolute 90% CI [+226, +1041] (first arm
> profitable in absolute terms at 90% confidence), profitable in all 3 regimes**
> (the 5-day-trend direction rule fixed arm1's rally-bleed hole: arm1 RALLY -$1.9k →
> arm1b RALLY +$16.3k). New files: `arm1b_trend.py` (the arm), `arm1b_backtest.py`
> (isolated 62-day backtest, rerun with `--report-only`), `sim_report.py` now does
> paired-vs-arm0 bootstrap + regime split + promotion verdict. Bug fixed:
> `events.py` was dropping all macro windows (label vs event key) — arm8 can now
> actually fire; re-run a fresh sim to give the sniper its first real test. Tests
> 268 pass (added T11 events, T12 arm1b). **Stage 0 (live-paper forward test before
> real money) is live:** arm1b seeded at $100k in the live tree, opted into
> fast_clock/scoreboard via user env `LEAGUE_EXTRA_ARMS=arm1b` (setx), runs at OPEN
> via step 4b in `02_RUNBOOKS.md`. Go/no-go criteria for real money:
> `experiments/design/STAGE0_FORWARD_TEST.md` — **metric is expectancy + CI, NOT
> win%.** Note: the env var takes effect for sessions started AFTER the setx; a
> session already running when it was set may open an arm1b position but won't manage
> its exits until the next fast_clock process — harmless, self-heals next session.
>
> **UNIVERSE EXPANDED to 50 (2026-07-09).** `universe/config.py` now has 50 liquid
> optionable tickers (added megacap tech, more semis, AI/software, storage, index
> ETFs). arm0 stays on its 8-ticker `.env` diet — `step1.py`/`step3.py` restrict to
> `TRADE_UNIVERSE`, freeze fetches all 50, so the split is automatic and arm0's
> per-ticker cost is unchanged. news limit now scales with universe size
> (`freeze_snapshot.py`). Purpose: ~3x event density for the sniper (arm8, now
> unblocked by the events.py fix) and Time Traveler (arm9), richer menus for arm2/
> arm10. **Takes effect at the next live freeze.** Caveat: the run2 backtest snapshots
> cover only the original 17 — a *historical* 50-ticker backtest needs the Feb–Jun
> dataset rebuilt for the 33 new names (Time Machine bulk build); until then the
> expansion is validated forward on live paper. The 4 pre-existing `test_expansion.py`
> failures + 1 `test_internal.py` failure are stale tests from the prior agent's
> risk.py/strategies edits (confirmed: they fail identically on the committed
> 17-ticker universe) — NOT caused by the expansion; worth cleaning up separately.

---

## 0. Immediate continuation — day loop is RUNNING (2026-07-08 PM)

**TL;DR:** The scored-window day loop (§1's "actual next step") is built and executing
on **GPT-5.5/Codex**, fully off the Claude budget. **16 of 62 days are done
(2026-04-01 → 2026-04-23), zero `run_log` failures.** An unattended supervisor is
grinding the rest automatically across Codex quota windows. Live log with every day's
timestamp: **`experiments/sim/DAYLOOP_PROGRESS.md`** (read this first).

### New scripts (all in `experiments/`, all committed to the working tree, not yet git-committed)
| File | Role |
|---|---|
| `sim_dispatch.py` | Answers a day's pending prompts via `codex exec` in WSL — parallel workers, JSON-validate + retry. Honors §7.1 hygiene (sim date = "today", no web, prompt-path only). |
| `sim_grind.py` | Sequential day-loop driver: open-code → dispatch → open-apply → close-code → dispatch → close-apply, one day at a time. Resumable (skips done days), STOPS on any failure so a broken day can't poison downstream days. |
| `sim_supervise.py` | Wraps `sim_grind`; on a Codex usage-limit stop it parses the reset time, sleeps, and auto-resumes. Loops until the whole window is done. |

### The run: `experiments/sim/run2/`
Fresh run id. Feb–Mar **warm-up archive staged** (41 open snapshots → Arm 9 starts
mature per design §2) + `calendar.json` copied from run1. Days 04-01 → 04-23 complete.

### What's happening right now
Background supervisor launched 16:01, **sleeping until ~20:11** (first Codex quota
reset), then auto-resumes. GPT-5.5 buys **~16 sim days per quota window**, so ~3 more
windows (spread over tonight) finish all 62 days with no attention.

### How to check status
```bash
tail -30 experiments/sim/DAYLOOP_PROGRESS.md
ls experiments/sim/run2/arms/arm0/decisions | grep -o '2026-..-.._close' | sort -u | wc -l   # days done (target 62)
grep -c '"ok": false' experiments/sim/run2/run_log.jsonl                                       # must stay 0
```

### How to resume the loop manually (if the supervisor died, or to drive it yourself)
```bash
python experiments/sim_grind.py --run run2 --start 2026-04-01 --end 2026-06-30 --workers 4
```
Idempotent — skips the done days, re-dispatches any pending prompts. Or run
`sim_supervise.py` with the same args to get the auto-quota-wait wrapper again.

### ⚠️ Do NOT run two grinders on run2 at once
The supervisor is still going. Before you manually resume, take the loop onto Claude,
or start a fresh session that touches run2, **stop the supervisor first** (else ledger
races corrupt the run):
```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -match 'sim_supervise|sim_grind' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

### You're getting Claude Pro Max — what changes
The all-Codex routing existed **only** to spare the old Claude budget. With Pro Max
that constraint relaxes. Options, best-first:
1. **Recommended — leave the Codex supervisor to finish.** It's free, unattended,
   already running, gives genuine cross-model diversity, and matches CLAUDE.md's own
   routing (bulk/mechanical prompt-answering → gpt-5.5). Spend Pro Max on analysis and
   the live League, not on re-doing bulk answering. If it's done by the time you read
   this, skip to §0 "What's left".
2. **Faster finish on Claude** — stop the supervisor (above), then for each remaining
   day run `sim_day.py` phases and answer the printed manifest with **isolated Claude
   subagents** (the original §7.1 flow) instead of `sim_dispatch.py`. No quota waits;
   costs Pro Max credits. Only worth it if you want it done in one sitting.
3. **Cross-model Arm 10 upgrade (now unblocked, optional).** This run's Arm 10 is
   gpt-vs-gpt (both rooms on Codex) — same-model consistency, not cross-model
   agreement. To get true cross-model for future days: have a Claude subagent write
   `…/arm10/prompts/<date>_<session>_response_claude.json` (room A) **before** calling
   `sim_dispatch.py --only arm10`, which then fills only the missing
   `_response_gemini.json` (room B) via Codex. Set `arm10_merge.MODEL="claude+gpt"` for
   honesty if you do this. Not worth retrofitting the 16 done days.

### What's left after the day loop completes (unchanged from §1, still the plan)
- **`sim_report.py` finishing touches** — paired arm-vs-arm weekly P&L bootstrap +
  regime splits (rout vs. grind). §1 item 1 / §8. Do this on run2's data; safe to write
  while the grind runs (it only reads ledgers). ~half a day.
- **V3 (fill realism) / V4 (batched-vs-full)** — need live snapshots / prompt budget.
- **POSTMORTEMS.md write-up** of run2 results + the Arm-9 mature-archive caveat (§2).
- **Honest model tags (cosmetic):** decision files say `model: "claude"` /
  `"claude+claude"` but every run2 decision was gpt-5.5-answered. The scoreboard scores
  P&L/trades, not the tag, so this is metadata only. To fix without touching live: give
  the shared `MODEL` constants in `sim_arm0.py`, `arm2_apply.py`, `arm9_apply.py`,
  `arm10_merge.py` an env-var override defaulting to the current live value.

---

## 1. The backtest: what's done, what's next

### Done and verified
- **Foundation + all 7 arms' harness code** — `experiments/*.py` — same code paths
  the live League uses (screener/fills/ledger/fast_clock/prompt builders replay
  unmodified). Isolated via `LEAGUE_DATA_DIR` env var (`common.DATA_ROOT`) so sim
  runs never touch live `experiments/snapshots/`, `arms/`, `state/`, `.env`.
- **258 unit tests pass**: `python experiments/test_backtest.py`.
- **Bulk snapshot dataset built and QA-passed**: `experiments/sim/snapshots_master/`
  — 206 files (103 open + 103 close), Feb 2 → Jun 30 2026, weekends/holidays
  skipped. Built by a GPT/Codex agent following `gpt_instructions.md` (that file
  is now historical record of *how* — the build itself is done, don't re-run it
  unless the dataset needs rebuilding). QA: `python experiments/qa_snapshots.py
  --dir experiments/sim/snapshots_master --expect-range 2026-02-02:2026-06-30` →
  PASS. Close-session traded-mid fraction median 85% (p10 76%); open-session median
  33% (p10 27%, correct by design — most contracts haven't traded yet at 9:31).
  Full narrative: `experiments/sim/BUILD_REPORT.md`.
- **Validation gates**: V1 (contract discovery) PASS. V2 (golden diff vs real
  snapshots) sound — residual mid errors are the trades-vs-quotes-midpoint floor,
  not bugs; rerun `golden_diff.py` against every new live snapshot pair to keep an
  eye on drift. V5 (dry-loop driver mechanics) PASS — `sim_day.py --phase
  all-no-llm` ran cleanly for 2026-04-06..04-10 in `experiments/sim/run1/` (arm1
  booked 5 trades, 1 benign non-recurring Windows file-lock error). Full status
  table: `experiments/design/03_BACKTEST.md` section 13.
- **Macro calendar seeded** in `experiments/sim/run1/calendar.json` (16 pre-
  registered CPI/FOMC/NFP dates). **Earnings dates: intentionally empty** — the
  build agent found no headline dated *before* an earnings date that named it, so
  it correctly wrote nothing rather than leak hindsight. This is fine for Arm 8
  (event-gated) — it'll just find few/no windows in the scored period, which is a
  legitimate (if weaker) test of that arm.
- **`experiments/sim/run1/`** currently only contains the 5-day dry-loop test
  (all auto-PASS/auto-hold, no real decisions). It's fine to keep using this run_id
  for the real scored-window loop, or start a fresh one (`run2`) — either way, wipe
  `sim/run1/arms/*/ledger.json` and `decisions/` first if reusing it, so dry-loop
  noise doesn't pollute real scores.

### Not done — this is the actual next step
1. **`sim_report.py` finishing touches** (paired arm-vs-arm weekly P&L bootstrap,
   regime splits rout-vs-grind) — see TODOs in the file, `03_BACKTEST.md` section 8.
   Half a day of code. Do this before or during the day loop, not after — you want
   to sanity-check scores as they accumulate, not just at the end.
2. **V3 (fill realism) and V4 (Arm-0 batched-vs-full)** — both need real decisions
   to compare against, so they'll naturally get evidence once the day loop starts.
3. **The scored-window day loop itself**: `sim_day.py` phase by phase
   (`open-code` → answer prompts → `open-apply` → `close-code` → answer → `close-
   apply`) for every trading day 2026-04-01 → 2026-06-30 (~63 days), sequential
   (ledgers/decision-history/base-rate archive feed forward day to day — cannot
   parallelize across days). Per day: `sim_arm0.py` batched prompts (2 groups at
   open, 1 at close) + arm2/8/9/10 prompts, answered by ISOLATED subagents per the
   hygiene rules in `03_BACKTEST.md` §7.1 (prompt file path only, no web tools, sim
   date framed as "today", no backtest framing). This is where GPT-5.5/Codex comes
   in — see below.

---

## 2. Using Codex/GPT-5.5 for the backtest (new since last handoff)

`CLAUDE.md` now has the full model-routing playbook — **read it before running any
of this**, especially the WSL invocation gotchas (never call `codex` directly from
PowerShell/Git Bash; use the scratch-`.sh`-file pattern; always `< /dev/null` and
`-C /mnt/c/...`; 60s+ timeouts). Summary of how it applies here:

- **Bulk/mechanical backtest work → gpt-5.5 via Codex.** The day-loop's LLM-answer
  step is exactly this: read a self-contained prompt file, answer it, write JSON.
  No taste required, high volume, clear spec. This is the textbook case for
  `codex exec -s read-only` (or `workspace-write` if it needs to write the response
  file itself) instead of a Claude subagent.
- **Why this matters now**: the live League's open session alone can burn a whole
  5-hour Pro window (see §4). The backtest day loop needs its own subagent budget
  every simulated day for ~63 days. Routing arm2/9/10-room-B (and arm0's batched
  prompts) through Codex instead of Claude subagents takes that entire cost off the
  Claude budget — live trading and backtest work stop competing for the same
  window.
- **Two-model design bonus**: routing arm10's room B through Codex instead of a
  second Claude subagent makes Arm 10 (Two Rooms) measure genuine **cross-model**
  agreement again, not same-model consistency — closer to the original spec than
  NO-GEMINI mode ever got. Tag decisions honestly (`model: "gpt-5.5"` for the
  Codex-answered side) if you do this — `arm10_merge.py`'s MODEL constants are
  where that tag comes from.
- **Recommended split**: arm0 (batched, 2-3 prompts/day) + arm2/9 + arm10-room-B →
  Codex/gpt-5.5. Arm 8 (belief tracking, needs judgment continuity across
  sessions) and any spot-checking of Codex's output quality → Claude subagent, per
  the "reviews need taste ≥ 7 or intelligence" guidance in CLAUDE.md.
- **Not yet built**: a driver that actually dispatches `sim_day.py`'s pending
  prompts to Codex instead of printing the "answer these via isolated subagents"
  manifest. Today `sim_day.py --phase open-code` etc. just lists pending prompt→
  response pairs (see `_print_manifest` in `experiments/sim_day.py`) for a human/
  Claude session to answer. Wiring a Codex-dispatch loop around that manifest
  (write each prompt to a Codex scratch script, run it, write the response JSON)
  is the natural next automation step before grinding through 63 days by hand.

---

## 3. What the League is (unchanged reference)

7-arm side-by-side experiment to find which decision architecture picks options
trades best. Full pre-registered design in `experiments/design/` — read
`00_OVERVIEW.md` first.

| Arm | Name | Decision maker | Book |
|---|---|---|---|
| 0 | Control | Claude (CLAUDE_TRADER.md runbook, 8-ticker diet) | REAL Alpaca paper account |
| 1 | Coin-Flip | pure code (deterministic hash direction) | virtual $100k |
| 2 | Menus + Checklists | Claude (spec says Gemini — NO-GEMINI mode) | virtual $100k |
| 7 | Mirror | pure code (fades every Arm 0 entry) | virtual $100k |
| 8 | Sniper's Ledger | Claude (event windows + Brier-scored beliefs) | virtual $100k |
| 9 | Time Traveler | Claude (spec says Gemini; base-rate replay) | virtual $100k |
| 10 | Two Rooms | Claude x2 isolated subagents (spec says Claude+Gemini) | virtual $100k |

All rules enforced in code: $5k/position cap, 2 open max (arm0 live: its own caps),
stop -30%, TP +40%, DTE<=1 exit, spread/mid <= 12% + bid >= $0.20 tradeability.
Scoring pre-registered in `00_OVERVIEW.md` — do not change it.

**NO-GEMINI MODE** still active for the *live* League (arm2/9/10-room-B answered by
Claude subagents, tagged `claude`/`claude+claude`). The backtest can now do better
per §2 above — consider whether to also flip live arm10 to Codex for room B once
the backtest proves the dispatch pattern out.

---

## 4. Live League status (as of 2026-07-08)

**Known issue — budget:** the 2026-07-08 open session used up the day's Claude
credits. Root cause: ~12+ heavy subagent calls per open session (8 per-ticker arm0
subagents + ~4 League-arm subagents), ~0.5-1M tokens. **Fix designed but not
applied to live**: batch arm0 into groups like `sim_arm0.py` already does for the
backtest (2 subagents × 4 tickers at open, 1 × 8 at close). Porting that to
`CLAUDE_TRADER.md`'s live subagent-spawn step is a pending decision — it changes
how the real-money-adjacent control arm makes decisions, so get explicit sign-off
before editing it. The Codex-offload angle in §2 is the other lever: moving the
League-arm subagents (not arm0 itself) off Claude entirely also meaningfully cuts
the live session's Claude cost.

**Known issue — holiday expiry bug, backtest-side fixed, live-side not yet:**
`data/options._next_expiry` picks expiries by weekday only, so on weeks where the
Friday expiry falls on a market holiday (Juneteenth, Good Friday) or a no-expiry
day (July 3 2026) it requests a chain that never existed and gets nothing back —
this explains historical "all LONG chains N/A" sessions. Fixed and verified in
`experiments/bt_common.py:expiry_for_date` (steps back to the prior business day;
empirically checked against Alpaca's contracts endpoint for Apr 3, Jun 19, Jul 3).
**Not yet ported to the live fetcher** — background task chip open for this
(`task_a12118cd` if still live in your session list). Low urgency until the next
holiday week approaches.

**Data quality note:** an earlier SPY position (`SPY260717C00747000`, +15.5%,
~$2,900 unrealized) disappeared from the real Alpaca paper account on 2026-07-07
with **no corresponding sell order in Alpaca's order history**. Not caused by
anything in this repo. Check the Alpaca paper dashboard's activity log directly if
this recurs — could be a manual close or a platform-side reconciliation quirk.

**Scheduling (Claude Code scheduled-tasks, not Windows Task Scheduler for these):**
`open-session` (~9:35 ET), `close-session` (~3:34 PM ET — note: earlier than the
nominal 3:50, so orders land before close), `midday-session` (~12:30 PM), `saturday-
session` (Sat ~10 AM). List/edit via the scheduled-tasks MCP tools, prompts under
`~/.claude/scheduled-tasks/*/SKILL.md`. These sessions do **not** start in the repo
root — that's why project-level `.claude/settings.json` permission rules didn't
apply to them; the fix was moving the tool allowlist to **user-level**
`~/.claude/settings.json` (bare tool names, `acceptEdits` default).

**Pure-code Windows Task Scheduler jobs** (separate mechanism, still running):
`League-MiddayClock` (12:30, redundant with the scheduled-tasks midday session —
harmless, both just re-freeze+fast_clock), `League-Scoreboard` (4:10 PM, rebuilds
`experiments/SCOREBOARD.md`). Both log to `experiments/cron.log`.

---

## 5. Key files quick reference

| File | Purpose |
|---|---|
| `CLAUDE.md` | Project docs **+ model-routing rules (Codex/gpt-5.5 usage) — read first** |
| `experiments/design/00_OVERVIEW.md` | League design, scoring, promotion/culling rules |
| `experiments/design/02_RUNBOOKS.md` | Live session prompts (NO-GEMINI amended) |
| `experiments/design/03_BACKTEST.md` | Backtest architecture + validation status table (§13) |
| `experiments/design/04_BACKTEST_TESTS.md` | T-series/V-series test plan |
| `experiments/design/POSTMORTEMS.md` | Weekly reviews + culled-arm postmortems |
| `experiments/sim/BUILD_REPORT.md` | The bulk snapshot build's own report — read for data caveats |
| `experiments/sim/snapshots_master/` | 206 rebuilt historical snapshots — the backtest's input |
| `experiments/sim_day.py` | Day-loop driver — phases print pending-prompt manifests |
| `experiments/sim_arm0.py` | Batched Arm-0 sim adapter (prompt build + apply) |
| `experiments/sim_report.py` | Scoring — expectancy/drawdown/CI done, paired comparison TODO |
| `experiments/qa_snapshots.py` | Dataset QA sweep (per-session traded-mid floors) |
| `experiments/test_backtest.py` | 258 offline unit tests, zero network |
| `experiments/common.py` | `DATA_ROOT`/`LEAGUE_DATA_DIR` isolation, run_log, decision schema |
| `experiments/run_log.jsonl` / `experiments/cron.log` | Live audit trails |
| `CLAUDE_TRADER.md` | Arm 0's live session runbook (8-ticker diet via `.env`) |
| `state/portfolio.json` | Arm 0 real-account state |
| `~/.claude/settings.json` | User-level tool allowlist (scheduled sessions need this, not project-level) |

## 6. Config snapshot

```
Decision engine:   Claude Code (Pro) for live League; GPT-5.5 via Codex CLI/WSL
                    now available for backtest bulk/mechanical work (see CLAUDE.md)
Alpaca:             paper trading = true
Arm 0 universe:     SPY,NVDA,AMD,AVGO,TSM,MU,SMH,SOXX  (.env TRADE_UNIVERSE)
League rules:       $100k books, 2 pos max (arm0 live: own caps), $5k/pos,
                    -30% stop, +40% TP, DTE<=1 exit
Live scheduling:    Claude Code scheduled-tasks (open/close/midday/Saturday)
                    + 2 pure-code Windows Task Scheduler jobs (midday/scoreboard)
Backtest dataset:   206 snapshots, 2026-02-02 -> 2026-06-30, QA PASS
Backtest status:    data layer done; scored-window day loop COMPLETE (62/62 days,
                    0 failures, run2) as of 2026-07-09 00:42 ET
Machine TZ:         Eastern (no offset math needed)
```
