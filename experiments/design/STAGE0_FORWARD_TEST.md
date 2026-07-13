# Stage 0 — Live-Paper Forward Test (gate before real money)

**Started:** 2026-07-09. **Owner:** operator (manual review at each weekend session).

## Why this exists

The run2 backtest (POSTMORTEMS, 2026-07-09) found the only arms that beat arm0 with a
90% CI clear of zero are the pure-code ones — arm1, arm7, and the new arm1b. But a
backtest cannot answer the two questions that decide real money:

1. **Are the sim fills real?** Sim marks open-session contracts at ~33% traded-mid;
   live fills cross the spread and slip. Every real fill is *worse* than sim, which
   pushes expectancy down — possibly through zero. Only live fills measure this.
2. **Does the edge survive out-of-sample?** run2 is one bull quarter. arm1b's edge in
   particular leans on trend-persistence (its +$16k RALLY bucket is momentum working in
   an uptrend); a forward window with different tape is the only honest test.

Stage 0 runs the candidates on the **real Alpaca paper account's sibling virtual books**
(zero capital at risk) until they clear the go/no-go bar below. Only then does any arm
get real money, and even then at reduced size.

## What's being tested

| arm | status entering Stage 0 | why it's here |
|---|---|---|
| arm1b (trend) | **lead candidate** — sim +$635/trade, abs 90% CI [+226, +1041], profitable in all 3 regimes | first arm with absolute-positive expectancy at 90% confidence |
| arm1 (coin-flip) | proven *relative* to arm0 (paired CI clear), abs CI straddles 0 | the discipline-only control; cheapest possible baseline |
| arm7 (mirror) | sim +$460/trade but **parasitic** (only exists by fading arm0) | keep only if you commit to running arm0 as a signal generator |

arm2/arm8/arm9/arm10 are NOT Stage-0 candidates — they were unproven, negative, or never
ran (see POSTMORTEMS). Fix and re-backtest them before they earn a forward slot.

## The metric (do not use win%)

Rank and gate on **expectancy per trade (mean realized P&L)** with its bootstrap 90% CI,
guarded by **max drawdown** and **sample size**. run2 proved win% misleads: arm1 (47%
win) beat arm10 (50% win) on expectancy. Track via `python experiments/scoreboard.py`
(live tree) plus, once ≥5 live trades exist, the CI columns from a live-tree
`sim_report.py`-style read.

## Go / no-go criteria for real money (ALL must hold, per arm)

1. **Sample:** ≥ 20 closed trades on live paper (out-of-sample; run2 trades don't count).
2. **Absolute edge:** live expectancy > 0 with a **90% CI lower bound above 0**. ("Beats
   arm0" is not enough — arm0 loses money; the arm must make money in absolute terms.)
3. **Fill realism:** median live fill within tolerance of the sim-predicted fill for the
   same contract (see below). If live fills are systematically worse, subtract that drag
   from expectancy and re-check criterion 2 against the *adjusted* number.
4. **Drawdown:** peak-to-trough ≤ 10% of the book across the forward window.
5. **Regime honesty:** at least one non-rally stretch (chop or down week) observed, OR an
   explicit written acknowledgment in POSTMORTEMS that only a bull tape was sampled and
   size is set accordingly.

An arm that clears 1–5 is **eligible**, not mandatory. arm7's eligibility is conditional
on continuing to run arm0 unchanged as its signal source — if arm0 gets the POSTMORTEMS
fixes (counter-trend guard, thesis-break-only exits), arm7's edge likely dies; do not
promote arm7 into a world where its input no longer exists.

## Fill-realism check (criterion 3)

For each live entry, the decision file records the sim-model fill (`meta.fill`) the arm
*would* have paid; the live Alpaca fill is what it *did* pay (arm0 real acct) or the
`fills.py` model price (virtual arms — which is the thing under test). The check: over
the forward window, compare each virtual arm's booked entry price to a same-day
mid-quote from the live snapshot; report median and p90 slippage. Large or one-sided
slippage means the sim was optimistic and expectancy must be discounted. (This is the
V3 gate from 03_BACKTEST.md, finally run against live data instead of assumed.)

## Deployment plan once an arm clears the bar

- **First real money:** the single best-clearing arm (expected: arm1b), at **¼ of the
  $5k/position cap (~$1,250/position)**. Small because trend-following takes bigger
  drawdowns on reversals (arm1b sim maxDD $8.6k > arm1's $6.1k) and only one regime was
  sampled.
- **Scale up** only after a further ~20 real-money trades hold expectancy positive.
- **Second/third arm:** add only if it independently clears the bar AND is not
  correlated to the first (run2 showed all arms funnel through the same screener and hit
  the same names on the same days — two arms that trade the same tickers the same days
  are one bet, not two; size accordingly).

## Risks / honest caveats

- One bull quarter of sim, plus however long the forward test runs. No bear-market data.
- arm1b is trend-following: structurally strong in trends, whipsawed in violent
  mean-reversion. Its worst historical regime (ROUT, +$1.4k) was still positive here but
  thin (7 trades) — do not assume that holds in a real rout.
- Correlated entries across arms understate portfolio risk (see above).
- Paper fills, even live paper, are more forgiving than real-money fills (no market
  impact, instant fills). Real deployment should expect another small expectancy haircut
  beyond the paper fill-realism check.

## Universe expansion interaction (2026-07-09)

The league data universe was expanded to 50 tickers the same day (arm0 stays on its
8-ticker `.env` diet). This mostly serves the event-gated arms (8/9), but it also
**changes the pond the slate arms fish from** starting at the next freeze — arm1/arm1b/
arm7 will draw their screener top-4 from 50 names instead of 17. Consequence for this
test: arm1b's *forward* numbers on the 50-universe are not strictly comparable to its
17-ticker backtest (+$635/trade). That's acceptable — the forward test is meant to
measure deployment reality, and real deployment runs the full universe — but when
reading criterion 2 (absolute edge), remember the pond changed. arm1b's very first
forward trade (2026-07-09, ARM 340C) was opened on the 17-ticker snapshot before the
expansion took effect, so there is one overlapping data point.

## Operational status

- arm1b live ledger seeded at $100k; **first forward trade opened 2026-07-09**
  (ARM260717C00340000 x1 @ 17.99, trend=call on ARM +5.6% 5-day).
- arm1 and arm7 already trading live paper since 2026-07-06 (arm1 +$430, arm7 +$3,992
  as of 2026-07-09 — early, ignore until ≥20 trades).
- Opted into `fast_clock`/`scoreboard` via user env `LEAGUE_EXTRA_ARMS=arm1b` (setx);
  both now honor that hook so the clock and the board always cover the same books.
- Runs at OPEN via step 4b in `02_RUNBOOKS.md`.
- Review cadence: weekend session — read the live scoreboard, log a line here, and check
  each candidate's progress toward the 5 criteria.
