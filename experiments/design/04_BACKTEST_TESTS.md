# Backtest test suite plan

Companion to `03_BACKTEST.md`. Two layers, run in this order:

- **T-series** — offline unit tests in `experiments/test_backtest.py`. Zero network,
  zero prompts, run in seconds. These gate every code change (same role as
  `test_internal.py` / `test_expansion.py` at repo root).
- **V-series** — validation gates from 03_BACKTEST.md §9. V1–V3 cost only Alpaca data
  calls (free); V4–V5 are the only ones that touch prompt budget. **No bulk-run prompt
  is spent until V1–V3 and the full T-series pass.**

Conventions (inherited from 00_OVERVIEW.md): `python` not `python3`, ASCII-only
output, every script appends a `run_log.jsonl` line, exit 0 for "nothing to do",
non-zero only for real errors. All sim scripts honor `LEAGUE_DATA_DIR`.

---

## T-series — offline unit tests (`experiments/test_backtest.py`)

### T1 — IV solver round-trip (`bt_common.solve_iv`)
For a grid of (S, K, T, iv) spanning ITM/ATM/OTM, DTE 1–45, iv 0.10–1.50:
`bs_price -> solve_iv -> recovered iv` within 1e-3. Degenerate inputs (price below
intrinsic, price ~ 0, T <= 0) return None instead of raising or fabricating.

### T2 — BS greeks sanity (`bt_common.bs_greeks`)
Call delta in (0,1), put delta in (-1,0); call_delta - put_delta ~ e^-qT ~ 1 (within
2e-2 at r=0.04); ATM |delta| ~ 0.5 +- 0.1; gamma/vega > 0; theta < 0 for long options.
Spot checks against the values the live snapshot shows for 2026-07-04 contracts —
loose tolerance (|delta| error < 0.10), since feed differences are acceptable but
sign/scale errors are not.

### T3 — strike grid synthesis (`bt_common.strike_grid`)
Grid covers [price*(1-radius), price*(1+radius)] with no gaps at the declared steps;
includes the union of plausible exchange steps (0.5 / 1 / 2.5 / 5) so the V1 probe
can discover the true grid by elimination; SPY at $745 radius 1.1% yields all $1
strikes 737–753 among candidates.

### T4 — expiry selection for a past date (`bt_common.expiry_for_date`)
Same weekday tables as `data/options._next_expiry` but with `today` injected.
Fixtures: mwf schedule from a Tuesday picks Wednesday for DTE 1–3; weekly schedule
from 2026-04-15 (Wed) with DTE 4–14 picks Friday 2026-04-24; DTE 15–45 picks the
first Friday >= 15 days out; result never violates min_dte/max_dte; matches the live
function's choice when today == the real current date.

### T5 — spread model fit/apply (`spread_model.py`)
Fit on synthetic observations with known per-cell distributions -> recovered cell
values equal the requested percentile; hierarchical fallback (ticker+bucket ->
ticker -> global) exercised by querying a cell never observed; `apply` returns
bid < mid < ask, bid >= 0, spread symmetric around mid; percentile parameter shifts
spreads monotonically. Fitting on the real `2026-07-04_close.json` produces a model
file with >= 15 tickers and a global fallback.

### T6 — snapshot schema compatibility (`rebuild_snapshot.py` output)
The rebuilt snapshot's structure is validated against the real frozen snapshot as
schema reference: same top-level keys, same per-ticker keys, same per-chain keys,
same per-contract keys (plus `meta.synthetic_quotes` marker at top level only).
Types match field-by-field. This test runs on any rebuilt file present; skipped
(with a printed SKIP) if none has been built yet.

### T7 — LEAGUE_DATA_DIR isolation (`common.py` patch)
Run a child `python -c` process with `LEAGUE_DATA_DIR=<tmp>`: `common.SNAPSHOTS_DIR`
etc. all point under tmp; `ledger.load("arm1")` creates the ledger under tmp and
NOT under `experiments/arms/`; `events.load_calendar` reads the tmp calendar. A
second child process WITHOUT the env var sees the live paths. The live
`experiments/arms/*/ledger.json` files are byte-identical before/after.

### T8 — golden diff harness (`golden_diff.py`)
Feed it the real snapshot vs. a copy perturbed in known ways (price +0.50, one
contract's mid doubled, three contracts deleted, IV +0.10) -> the report flags
exactly those categories with the right magnitudes; identical files -> all-PASS with
zero errors. Threshold table below is encoded in the harness, not the test.

### T9 — sim_day driver mechanics (`sim_day.py --no-llm`)
In a tmp LEAGUE_DATA_DIR seeded with the real snapshot renamed to a fake sim date:
phase sequence runs end-to-end; ledger backup exists before mutation and restores
cleanly; `has_decision` idempotency skips a re-run day; `--no-llm` writes auto-PASS
decisions for arms 2/9/10 and auto-hold for arm0; fast_clock runs on both sessions;
run_log lines appear under the tmp dir only.

### T10 — arm0 batched prompt build/parse (`sim_arm0.py`)
- `--build` on the real snapshot writes 2 open-session prompt files; group A's file
  contains SPY/NVDA/AMD/AVGO data and NO TSM/MU/SMH/SOXX content (leakage is
  within-group only, by design); prompts contain each ticker's chains, news, open
  positions, and per-`"TICKER:strategy"` stats from the sim ledger.
- Response parser: a fixture response JSON keyed `"TICKER:strategy"` round-trips into
  league decision files with `arm: "arm0"`.
- Apply-time gates (all in code): confidence below strategy threshold -> hold
  (medium 0.60 / long 0.55; close-session new entries 0.72); untradeable contract
  (fails `fills.is_tradeable`) -> rejected + logged; sell_to_close for a position not
  in arm0's ledger -> blocked; league caps (2 open, $5k) enforced via `ledger.py`
  refusal paths; buy in a direction already held for that ticker+strategy -> blocked.
- Malformed model output (bad JSON, unknown ticker, missing keys) -> that entry is
  skipped with a logged error, never a crash, never a partial fill.

### T-regression — existing suites still pass
`python test_internal.py` and `python test_expansion.py` (repo root) and the
foundation selftests (`fills.py --selftest`, `pricing.py --selftest`,
`ledger.py --selftest`) all pass after the `common.py` patch — proves the live League
is untouched by the sim changes.

---

## V-series — validation gates (03_BACKTEST.md §9, expanded)

### V1 — expired-contract discovery (Alpaca calls only)
```
python experiments/v1_contracts_spike.py --date 2026-04-15 --tickers SPY,NVDA
```
PASS: for each ticker x {medium, long} expiry as-of that date, EITHER the contracts
endpoint (`status=inactive` / `active`) returns >= 80% of the strikes a same-schedule
live chain shows today (scaled to the same radius), OR the strike-grid + bars-probe
fallback does. Record which path won — `rebuild_snapshot.py` uses the winner.
FAIL: neither path finds >= 80% -> chains can't be reconstructed; backtest halts here.

### V2 — golden snapshot diff (Alpaca calls only)
```
python experiments/rebuild_snapshot.py --date 2026-07-04 --session close --out-dir <tmp>
python experiments/golden_diff.py --real experiments/snapshots/2026-07-04_close.json --rebuilt <tmp>/2026-07-04_close.json
```
Thresholds (encoded in golden_diff.py):

| Metric | PASS threshold |
|---|---|
| underlying price abs diff | <= $0.05 (IEX-vs-SIP tolerance) |
| daily_bars closes | <= $0.05 each |
| chain membership overlap (non-null-mid OCC sets) | >= 90% per ticker-chain |
| mid abs error | median <= half the real spread; p90 <= full spread |
| IV abs error | median <= 0.03 |
| synthetic vs real spread% | synthetic median >= real median (err wide), <= 2x real p75 |
| tradeability agreement (`fills.is_tradeable` on both) | >= 85% of common contracts |

Every future live trading day adds two more golden pairs; rerun V2 against each and
watch the trend. A regression here invalidates sim scores produced since.

Run parity rebuilds with `--feed iex` (the live freezer's feed); production sim
snapshots use the default SIP feed. Check `meta.mid_src_*` counts in the rebuilt
file: a pair where `traded` is near zero (holiday/weekend snapshot) is a stress
benchmark, not a gate — the 2026-07-04 pair is exactly this (see 03_BACKTEST.md
section 13).

### V3 — fill realism (Alpaca calls only, needs >= 1 week of live snapshots)
For every tradeable contract in live snapshots, compare `fills.fill_price` computed
from synthetic quotes vs. from real quotes. PASS: median bias <= $0.01 and synthetic
fills are NOT systematically better (one-sided sign test p > 0.05). FAIL -> raise the
spread-model percentile and refit until PASS.

### V4 — arm0 batched vs full (prompt budget: ~1 overlap week, ~130 calls)
Same 5 snapshots, two run_ids, modes batched and full. PASS: >= 70% same-direction
agreement on (ticker, strategy) actions and no systematic sizing divergence. FAIL ->
shrink groups (4 -> 2 tickers) or fall back to full mode for the bulk run.

### V5 — dry loop (zero prompts)
`sim_day.py --no-llm` over one seeded week. PASS: zero unexplained exceptions in the
sim run_log, arm1 books trades, fast_clock fires a synthetic stop (seed one position
below -30% to force it), scoreboard.py renders the sim tree.

---

## Decision-variance probe (post-bulk, prompt budget ~3x27 calls)
Re-run one fixed week 3x with identical snapshots and fresh ledgers. Report per-arm
action agreement across runs. Arms 1/7 must be bit-identical (harness-noise control —
any variance there is a bug, fix before publishing scores).

## Where results land
- T-series: console + one run_log line per invocation.
- V-series: each writes `experiments/sim/validation/V<n>_<date>.json` + prints a
  PASS/FAIL summary; 03_BACKTEST.md §9 status table gets updated by hand when a gate
  flips.
