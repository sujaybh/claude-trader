# The Time Machine — historical backtest of the League

**Status:** as of 2026-07-07, the historical dataset is built and QA-passed (206
snapshots, Feb 2 - Jun 30 2026, `experiments/sim/snapshots_master/`; see
`experiments/sim/BUILD_REPORT.md`). V1, V5 PASS; V2 sound (residuals are the
trades-vs-quotes floor, not bugs); V3/V4 pending. **Not yet started: the actual
scored-window LLM-arm day loop** — everything below is data/harness prep for it.
258 unit tests pass (`experiments/test_backtest.py`).
**Goal:** replay all 7 arms against real past market data, using the *same code paths*
(screener, fills, ledger, fast_clock, prompt builders, apply scripts) the live League
uses, and produce per-arm scores in bulk — before/alongside the live 6–8 week run.

The guiding principle: **the backtest is the live League pointed at reconstructed
snapshots.** Every arm already reads exactly one input (the frozen snapshot JSON) and
writes to exactly one place (its ledger + decision files). If we can rebuild honest
snapshots for past dates, ~90% of the system replays unmodified.

---

## 1. What is exactly replayable vs. what must be modeled

| Snapshot field | Historical source | Fidelity |
|---|---|---|
| underlying price, daily_bars, intraday_bars | Alpaca stock bars (historical SIP is free; only real-time SIP is paid) | exact |
| VIXY | Alpaca daily/minute bars | exact |
| news (headlines, timestamps, symbols) | Alpaca News API — supports `start`/`end`, archive goes back years | exact |
| option contract universe (strikes, expiries, OCC symbols) | Trading API `GET /v2/options/contracts` with `status=inactive` for expired ones; fallback: synthesize strike grid + probe with bars (see §3.2) | exact once discovered |
| option **mid** price | Alpaca historical option **bars** (minute/hourly) — bar close at snapshot time ≈ traded price ≈ mid | good (trade-through prices, not quote mids; illiquid contracts have stale/no bars) |
| option **bid/ask** | **NOT AVAILABLE** historically (SDK 0.43.4 has `OptionBarsRequest`/`OptionTradesRequest` but only `OptionLatestQuoteRequest`) | must be **synthesized** via a spread model (§3.3) |
| IV, delta, greeks | not available historically | **computed**: solve IV from mid via bisection on `pricing.bs_price`, then BS delta — same formulas the League already trusts for marking |
| open_interest | not needed (live freezer writes it but nothing reads it) | omit |

The bid/ask gap matters because three load-bearing rules consume it:
`fills.is_tradeable` (spread/mid ≤ 12%, bid ≥ $0.20), `fills.fill_price`
(quarter-spread crossing), and `screener` spread_q. Hence the spread model + the
calibration/sensitivity work in §3.3 and §8.

---

## 2. Time windows

Constraint that dominates everything: **Claude's knowledge cutoff is January 2026.**
Any simulated day before the cutoff is contaminated — the model may "remember" what
happened next. Any day after it is clean (same epistemic position as live trading).

| Window | Dates | Purpose |
|---|---|---|
| **Warm-up archive** | 2026-02-02 → 2026-03-31 (~40 trading days) | Snapshots only, no decisions. Feeds Arm 9's base-rate replay and Arm 8's pathwise settlement so the LLM window starts with a mature archive. Code-only cost: zero prompts. |
| **Scored window** | 2026-04-01 → 2026-06-30 (~63 trading days) | All 7 arms trade. This quarter contains real regime variety: the June semi rout (KLAC/LRCX/AMAT −7 to −12%), CPI/FOMC prints, the Iran headline whipsaws, MU/AVGO earnings — exactly the tape the League is supposed to discriminate on. |
| **Core window (budget fallback)** | 2026-05-04 → 2026-06-26 (40 trading days, 8 weeks) | If prompt budget forces a cut, score this and keep Feb–Apr as warm-up. 8 weeks matches the pre-registered live experiment length. |

Do **not** extend before Feb 2026. More data is not worth lookahead contamination.

Note on Arm 9 fairness: the live League started with a 1-day archive; the sim gives
Arm 9 a 2-month archive from day one. That's deliberate — it tests Arm 9's steady state
rather than its cold start. Record this in the report.

---

## 3. Snapshot reconstruction (`rebuild_snapshot.py`)

New script. **Output schema must be byte-compatible with `freeze_snapshot.py` output**
(same keys, same rounding, same per-strategy chain layout), plus one honesty marker:
`"meta": {"synthetic_quotes": true, "rebuilt_at": <ts>}`.

```
python experiments/rebuild_snapshot.py --date 2026-04-15 --session open
python experiments/rebuild_snapshot.py --range 2026-02-02:2026-06-30 --sessions open,close
```

### 3.1 Underlying data — match live freezer semantics exactly

The live freezer runs at ~9:31/~15:50 and takes "latest daily bar" which is the
*partial* day so far. Reconstruct the same view:

- **open session (as-of 9:31 ET):** minute bars 9:30–9:31 → `price` = last close;
  today's partial `daily_bars[-1]` built from minute bars so far; previous 4 daily bars
  complete; `change_pct` vs. prior close; `intraday_bars` = last 20×5-min bars ending
  9:31 (spans yesterday's close + today's first bar, same as live).
- **close session (as-of 15:50 ET):** same construction cut at 15:50.
- Prefer the 9:31–9:35 bar over the 9:30 auction print if the 9:30 bar is degenerate
  (opening-auction noise), and log when this substitution happens.
- VIXY: same-day bar as of the cut time.

### 3.2 Option chains

For each ticker × strategy chain (medium/long everywhere, short for SPY only):

1. **Expiry selection:** reuse `data/options._next_expiry` logic but parameterized by
   the sim date instead of `date.today()` (lift the function, pass `today` in — do not
   fork the weekday tables).
2. **Contract discovery:** `GET /v2/options/contracts` with
   `underlying_symbols`, `expiration_date`, strike bounds, `status=inactive` (expired)
   or `active` (still-listed). **Validation gate V1 (§9) tests whether Alpaca returns
   long-expired contracts.** Fallback if it doesn't: synthesize the strike grid
   (SPY: $1 steps; stocks: $2.50/$5 by price level), build candidate OCC symbols, and
   probe them with one batched `OptionBarsRequest` — symbols that return bars existed.
3. **Mid:** last option-bar close at/before the cut time (minute bars; fall back to
   hourly/daily bar if the contract didn't trade that minute). If the last trade is
   older than the session's staleness limit (open: same morning; close: same day),
   mark the contract `mid=None` — the live snapshot has null mids too, and downstream
   code already handles them (untradeable, screener 999).
4. **IV/greeks:** bisection-solve IV from mid with `pricing.bs_price` (r=0.04, the
   League's documented choice), then BS delta/gamma/theta/vega at that IV. Contracts
   with no mid get `iv=None, delta=None` (arm2's menu already skips null-delta).
5. **bid/ask:** synthesized — see 3.3.

### 3.3 The spread model (the one honest fake)

`spread_model.py` — fits spread% = f(ticker, moneyness bucket, DTE bucket, mid level)
from **real frozen snapshots**: `2026-07-04_close.json` today, plus every live League
day going forward (each live day adds 2 more calibration snapshots covering all 17
tickers × chains). After the first live week there will be ~10 real snapshots ≈
thousands of (contract → real spread) observations.

- Fit: median spread% per (ticker, |moneyness| bucket, DTE bucket), hierarchical
  fallback to (ticker), then (all). Persist to `experiments/sim/spread_model.json`.
- Apply: `bid = mid·(1 − s/2)`, `ask = mid·(1 + s/2)`, floor bid at 0.
- **Bias direction check:** synthetic spreads must err *wide*, not tight — a
  too-tight model inflates every arm's simulated edge. Calibrate to the 60th–70th
  percentile of observed spreads rather than the median if validation (§9 V3) shows
  fill-price optimism.

---

## 4. Isolation from the live League

The sim must never touch `experiments/snapshots/`, `experiments/arms/`,
`experiments/calendar.json`, or `run_log.jsonl` — Arm 9 replays the snapshot archive
and `has_decision()` scans decision dirs, so cross-pollution corrupts *both* worlds.

**One small patch to `common.py`** (the only change to existing League code):

```python
_DATA_ROOT = os.environ.get("LEAGUE_DATA_DIR", EXPERIMENTS_DIR)
SNAPSHOTS_DIR = os.path.join(_DATA_ROOT, "snapshots")
ARMS_DIR      = os.path.join(_DATA_ROOT, "arms")
RUN_LOG       = os.path.join(_DATA_ROOT, "run_log.jsonl")
CALENDAR_FILE = os.path.join(_DATA_ROOT, "calendar.json")
```

Every sim process runs with `LEAGUE_DATA_DIR=experiments/sim/<run_id>` and gets its own
snapshots/arms/calendar/run_log tree. Live behavior is unchanged when the env var is
absent. Multiple sim runs (variance probes, parameter sensitivity) are just different
run_ids.

Two known sharp edges this also fixes:
- `newest_snapshot()` sorts by **mtime** — fine in sim because the driver writes/copies
  snapshots in date order, but the driver should still pass `--snapshot` explicitly to
  every script that accepts it.
- `has_decision(date, session)` idempotency works per sim date naturally; to re-run a
  day during debugging, delete that date's decision files + restore the ledger backup
  the driver makes before each day (§6).

---

## 5. The arms in sim mode

| Arm | Change needed |
|---|---|
| 1 Coin-Flip | none — deterministic hash, runs on any snapshot |
| 7 Mirror | none — reads arm0 decision exports from the sim tree |
| 2 Menus | none — prompt builder/apply already snapshot-driven |
| 9 Time Traveler | none — richer archive is the only difference |
| 10 Two Rooms | none |
| 8 Sniper's Ledger | needs a **backfilled calendar** (§5.2) |
| 0 Control | needs a **sim adapter** (§5.1) — it can't trade real Alpaca in the past |

### 5.1 Arm 0 sim adapter (`sim_arm0.py`)

Arm 0 is the reference everything is scored against, so it must exist in the sim — but
it normally runs the CLAUDE_TRADER.md pipeline against live Alpaca. The adapter:

- Builds each ticker's decision context **from the snapshot** (the snapshot already
  contains everything `llm/context.py` consumes: bars, chains scoped per strategy,
  filtered news) plus a **virtual arm0 ledger** (same `ledger.py` book as the others,
  but with Arm 0's own caps: its strategy confidence gates, 2-per-strategy limits, and
  risk.py rules re-applied in code).
- Spawns the same per-ticker subagents CLAUDE_TRADER.md specifies, on the 8-ticker
  diet universe, with the same system prompts + per-symbol track record (track record
  fed from the *sim* ledger stats, starting empty).
- Executes decisions through `fills.py` into the virtual book and exports league-schema
  decision files (so Arm 7 mirrors them, unchanged).

**Two fidelity modes** (decided by prompt budget, §7):
- `--mode batched` (default): tickers are grouped so Arm 0 costs **3–4 prompts/day
  total** — open session = 2 subagents x 4 tickers (group A: SPY,NVDA,AMD,AVGO;
  group B: TSM,MU,SMH,SOXX), close session = 1 subagent x all 8 (exit-leaning, plus a
  2nd only if the prompt would exceed size limits). Each subagent returns one JSON
  dict keyed `"TICKER:strategy"`, mirroring the live decisions-merge shape. Documented
  deviations vs. live: (a) tickers within a group share one context (cross-ticker
  leakage the live per-ticker isolation forbids), (b) one reasoning pass covers
  multiple tickers (shallower per-ticker attention). All risk gates stay in code at
  apply time, so leakage can only affect *judgment*, never rule enforcement.
- `--mode full`: one subagent per ticker per session (16 calls/day), faithful to the
  live runbook. Used only for the V4 overlap week that measures how much batched
  diverges from full before trusting batched for the bulk run.

### 5.2 Calendar backfill (`backfill_calendar.py` + one research session)

Arm 8 only wakes near events and Arm 2's checklist asks about imminent binaries, so the
sim needs `calendar.json` populated for Feb–Jun 2026. Rules to avoid hindsight:

- **Macro dates** (CPI/FOMC/NFP): schedule was public far in advance — backfill freely.
- **Earnings dates**: only dates knowable *ex ante*. Backfill from the reconstructed
  snapshots' own news headlines (the same way the live weekend session does it), via
  one Claude session that reads each week's snapshots and writes dated entries. Do NOT
  web-search "when did X report in April 2026" — that's the same information but
  arriving through a channel that also carries outcome knowledge; keep the sim's
  information diet identical to live.

---

## 6. The day loop (`sim_day.py` driver)

Days must run **sequentially** — ledger state, decision history, base-rate archive, and
Arm 8 beliefs all feed forward. The driver executes one sim day end-to-end and is the
unit of work a Claude Code session loops over:

```
sim_day --date D --run <run_id>:
  0. backup arms/ ledgers (cheap tar) — enables clean re-run of a broken day
  1. stage snapshot D_open.json into sim tree (pre-built by rebuild_snapshot.py)
  2. screener.py --snapshot D_open
  3. sim_arm0.py --session open           [LLM: 8 or 1 calls]
  4. arm1_coinflip.py, arm7_mirror.py     [code]
  5. arm2/8/9/10_build_prompt.py          [code]
  6. ANSWER PROMPTS                       [LLM: ~4 calls — see §7 hygiene rules]
  7. arm2/9/8_apply.py, arm10_merge.py    [code]
  8. fast_clock.py --snapshot D_open      [code]
  9. stage D_close.json  (this replaces the 12:30 midday clock — see note)
 10. fast_clock.py --snapshot D_close     [code — stops/TPs/DTE exits]
 11. sim_arm0.py --session close          [LLM]
 12. close-session position reviews for virtual arms with open positions   [LLM: 0–3]
 13. apply close reviews, final fast_clock
 14. if D is Friday: arm8_settle.py, weekly scoreboard.py checkpoint
```

**Midday-clock note:** live has a 12:30 mark (3 marks/day); the sim has 2/day unless we
also rebuild midday snapshots. Rebuild them **only for stop/TP accuracy**: a position
can breach −30% at 12:30 and recover by 15:50, and the live system would have stopped
out. Compromise: rebuild `D_midday.json` with **underlying bars + BS re-marks only**
(no option-bar pulls, no news — pricing.py already marks via BS when a contract isn't
in the chain), and run fast_clock on it between steps 8 and 9. Cheap, and closes the
biggest intraday-path fidelity gap.

---

## 7. Running the LLM legs with no API — subscriptions only

### 7.1 Claude (Pro) — the workhorse

A Claude Code session *is* the batch driver: it runs `sim_day.py` steps and spawns the
decision subagents, exactly like the live NO-GEMINI runbook, looped over dates.

**Subagent hygiene rules (lookahead containment) — these are hard requirements:**
1. Each decision subagent receives ONLY: the prompt file path (or, for arm0, the
   assembled context text) + "write JSON to <path>". No session narrative, no other
   arms' data, no sim commentary.
2. Subagents get **no web tools** (Read/Write only). A single WebSearch leaks July-2026
   knowledge into an April-2026 decision and poisons the whole run.
3. Prompts state the sim date as "today". Never mention that this is a backtest —
   framing ("this already happened") measurably changes model behavior.
4. The orchestrating session itself must not editorialize market context into any
   subagent prompt.

### 7.2 OpenAI (ChatGPT subscription) — restore the two-model design

The League's spec wanted Gemini as the second model; NO-GEMINI mode collapsed arms
2/9/10-room-B onto Claude. The OpenAI subscription can restore genuine
cross-model structure in the sim (and live, later):

- **Preferred: Codex CLI** — works on a ChatGPT subscription, scriptable like
  `claude -p`. Give it the identical instruction: "Read <prompt file>. Answer it. Write
  ONLY the JSON to <response file>." Arm 10 room B writes `..._response_gemini.json`
  (filename convention unchanged, plumbing untouched); set MODEL constants to `"gpt"`
  in arm2_apply/arm9_apply and `"claude+gpt"` in arm10_merge for the sim run.
- **Fallback: manual paste** — prompts are self-contained markdown; a human can paste
  each into ChatGPT and paste the JSON back. Viable at ~4 prompts/day but tedious for
  63 days; batch 5 days per sitting.
- If neither is reliable, keep NO-GEMINI mode in sim (claude+claude) — but then the sim
  and live measure the same thing, so decide once and match live.

### 7.3 Throughput & budget plan

Prompt-cost per sim day (calls ≈ subagent invocations):

| Mode | arm0 | arms 2/9/10/8 | close reviews | total/day |
|---|---|---|---|---|
| full | 16 (8 open + 8 close) | ~4–5 | ~2 | **~22** |
| batched | 3–4 (2 open + 1–2 close) | ~4–5 | ~2 | **~10** |

Realistic Pro throughput (subagents are token-heavy; 5-hour rolling windows):
roughly **2–4 full-mode days or 5–8 batched-mode days per window**, ~2 windows/day
sustainable. Therefore:

- **Recommended plan:** batched mode for the 63-day scored window ≈ **5–8 calendar
  days** of looped sessions (schedulable overnight via `claude -p`, same pattern as the
  existing Task Scheduler .bat gotcha notes), plus **one full-mode overlap week**
  (5 days ≈ 1–2 windows) for the batched-vs-full divergence check.
- Full-fidelity everything: 63 days ≈ 3+ weeks of grinding — only worth it if the
  batched-vs-full check fails.
- Offloading arms 2/9/10-B to Codex CLI removes ~3 calls/day from the Claude budget
  and buys back ~30% throughput.

**Sequencing means parallelism is limited to *within* a day** (the per-arm subagents of
one session can run concurrently; days cannot).

---

## 8. Scoring — `sim_report.py`

Per-run scoring reuses `scoreboard.py` verbatim on the sim tree (expectancy, max
drawdown, win rate, Brier for arm8, agreement rate for arm10 — pre-registered metrics,
unchanged). `sim_report.py` adds what a bulk backtest can that live can't:

1. **Bootstrap CIs on expectancy** — resample each arm's closed trades (10k draws);
   report 90% CI. With 20–60 trades/arm the CIs will be wide; showing them prevents
   false crowning.
2. **Arm-vs-arm paired comparison** — arms trade the same tape, so compare per-week
   P&L deltas (paired bootstrap), which is tighter than independent CIs.
3. **Equity curves overlaid** + per-regime splits (the June rout weeks vs. the April
   grind) — an arm that only wins in one regime should be visible.
4. **Pre-registered promotion test applied to sim results**: ≥15 closed trades, beats
   Arm 0 expectancy, no worse drawdown. The sim's headline output is: *which arms pass
   this against sim-Arm-0.*
5. **Decision-variance probe:** re-run one fixed week (5 days) 3× with identical
   snapshots and fresh ledgers. Report per-arm decision agreement across runs. LLM
   nondeterminism is part of the system; measure it instead of pretending scores are
   point values. Coin-flip and Mirror will be identical across runs (deterministic) —
   they double as harness-noise controls: any variance in *their* results is a bug.

Costs of the probe: ~27 lite-mode calls per extra run — cheap insurance.

---

## 9. Validation gates — spend zero prompt budget until these pass

**V1 — contract discovery (code only, ~30 min):** pick 2026-04-15; can we enumerate
expired SPY/NVDA contracts for its medium/long expiries? Test `status=inactive` on
`/v2/options/contracts`; if it won't return February–June expiries, prove the
strike-grid + bars-probe fallback finds ≥90% of strikes that a same-schedule live
chain shows today.

**V2 — golden snapshot test (code only, the big one):** rebuild `2026-07-04_close`
with `rebuild_snapshot.py` and diff it field-by-field against the *real* frozen
`experiments/snapshots/2026-07-04_close.json`. Assert: prices within pennies, chain
membership overlap ≥90%, mid errors < half the real spread, IV errors < 3 vol points,
synthetic spread% distribution vs. real. **Every live trading day adds two more golden
pairs** — rerun the diff against each new live snapshot and track error trends in the
sim report. This is the single strongest honesty check the project has; a failing V2
means sim scores are fiction.

**V3 — fill realism:** for the July+ live period, compare `fills.fill_price` on
synthetic quotes vs. real quotes for the same contracts. If synthetic fills are
systematically better than real-quote fills, widen the spread model percentile (§3.3)
until the bias is ≤ 1 cent median.

**V4 — arm0 batched vs. full:** one overlap week both modes, same snapshots, separate
run_ids. Compare decisions (same tickers? same direction?) and week P&L. Divergence
beyond sign-agreement ~70% → bulk run must use full mode (or smaller groups).

**V5 — dry loop:** run the full day loop for one week with a `--no-llm` flag (arms
2/8/9/10 auto-PASS, arm0 auto-hold) to shake out driver/path/idempotency bugs at zero
prompt cost. Arm 1 and fast_clock results over this week double as the foundation's
regression test.

---

## 10. Known fidelity gaps (accepted and documented — don't silently "fix")

1. **Synthetic spreads** — mitigated by V2/V3 calibration + wide-side bias; still the
   #1 caveat on any sim score.
2. **Trade-through mids on illiquid contracts** — stale bars → stale mids; staleness
   nulling (§3.2.3) converts this to "untradeable", which live snapshots also show.
3. **Two/three marks per day** — a position whipsawing intraday may stop out at a
   different price than live; midday BS-remark clock (§6) narrows but doesn't close it.
4. **No liquidity/size model** — 1–5 contract clips at quarter-spread is realistic for
   these names; unchanged from the live League's own fill model, so arms remain
   comparable to live results.
5. **Model drift** — the sim's Claude (July 2026) is the same model family as live, but
   any future model change mid-experiment breaks sim↔live comparability; record model
   versions in every decision file's `meta` (already in the schema).
6. **News completeness** — Alpaca/Benzinga archive is what it is; the live freezer uses
   the same source, so sim and live see the same universe of headlines. Exact parity.
7. **Arm 9's mature archive** from day one (§2) — favorable to Arm 9 vs. its live cold
   start; noted in the report.

---

## 11. Build order & effort

| # | Deliverable | Depends on | Effort |
|---|---|---|---|
| 1 | `common.py` LEAGUE_DATA_DIR patch + sim tree scaffold | — | tiny |
| 2 | V1 contract-discovery spike | — | half-day |
| 3 | `rebuild_snapshot.py` (underlying + news first, then chains) | 2 | 1–2 days |
| 4 | `spread_model.py` + V2 golden diff harness | 3 | 1 day |
| 5 | Bulk snapshot build: warm-up + scored windows (+ midday underlying-only) | 3,4 | hours of API time, unattended |
| 6 | `backfill_calendar.py` + calendar research session | 5 | half-day |
| 7 | `sim_day.py` driver + V5 dry loop | 1,5 | 1 day |
| 8 | `sim_arm0.py` adapter (batched mode first) | 7 | 1 day |
| 9 | V3 fill realism + V4 batched/full overlap week | 8 | 1 day + prompt budget |
| 10 | The bulk run (63 days, batched, scheduled sessions) | 9 | ~5–8 calendar days |
| 11 | `sim_report.py` + variance probe + write-up in POSTMORTEMS.md | 10 | 1 day |

Total: ~1 week of build, ~1.5–2 weeks of (mostly unattended) run time.

---

## 12. What the sim can and cannot conclude

It CAN: rank decision architectures on identical tapes with far more trials than the
live run will accumulate; kill obviously-broken arms before they waste live weeks;
measure decision variance; pressure-test every harness rule against a violent tape
(June rout) at zero risk.

It CANNOT: prove an edge net of real microstructure (synthetic spreads), or promote an
arm to the real account by itself — the pre-registered promotion rule runs on **live**
League results. Sim results inform culling and prompt iteration, not promotion.

---

## 13. Validation status (update as gates flip)

| Gate | Status | Date | Notes |
|---|---|---|---|
| V1 discovery | **PASS** | 2026-07-05 | SPY/NVDA/INTC x medium+long: contracts endpoint AND grid+bars probe each find 100% of the union, 100% cross-path agreement. NVDA's 4-strike result is its real $2.50 grid inside a 3% radius, not a miss. Path A (contracts endpoint, status active+inactive) is the primary; cache under `sim/cache/contracts/`. |
| V2 golden diff | **PARTIAL** | 2026-07-07 | Three golden pairs run. 2026-07-04_close (Saturday stress pair): 157/226 — 0% traded mids, irreducible holiday staleness; fixes extracted: IEX feed flag, trading-day-time IV carry-forward, half-day calendar, neighbor-IV modeled mids. 2026-07-06 pairs (first live League day): **rebuild cutoff must match the real snapshot's actual `ts`** (the live session froze "open" at 12:30 and close at 15:34, not 9:31/15:50) — `--cutoff` flag added; with matched clocks: open 168/226, close 141/226. Remaining failure anatomy: (a) underlying price diffs $0.1-1.1 = last-trade-at-freeze-instant vs completed-5-min-bar close on a -7% rout afternoon (tape noise; prior daily bars match exactly); (b) mid errors cluster at ~half-spread, the **theoretical floor for trades-based reconstruction** (real snapshots carry quote midpoints; trades sit ~half-spread from mid by construction). Interpretation: underlying = exact within tape noise; membership = fixed; mids = accurate to the trade/quote gap. The thresholds were written for exact replay and need loosening to max($0.05, 0.1%) for price and explicit trade-vs-quote tolerance for mids — do that only with more golden pairs as evidence (each live day adds two; pass --cutoff from the real ts when rerunning). V3 (fill realism) is the gate that measures what actually matters for scores. |
| V3 fill realism | pending | — | needs >= 1 week of live snapshots |
| V4 batched vs full | pending | — | needs prompt budget |
| V5 dry loop | **PASS** | 2026-07-07 | GPT/Codex bulk-build agent ran `sim_day.py --phase all-no-llm` for 2026-04-06..04-10 in `sim/run1`. Arm1 booked 5 trades with a clean equity curve; 128 run_log entries, 1 explained failure (Windows `.tmp`-rename race in arm8_build_prompt, self-healed, did not recur). Full report: `experiments/sim/BUILD_REPORT.md`. |
