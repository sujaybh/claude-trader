# League Postmortems and Weekly Reviews

Culled-arm postmortems (week 4 rule, 00_OVERVIEW.md) and the weekend session's
10-line weekly reviews are appended below, newest last.

---

## Backtest run2 full-window review (2026-04-01 → 2026-06-30, written 2026-07-09)

Scope: the historical "Time Machine" backtest, run id `run2`, all 62 trading days
complete, 0 `run_log` failures. Days 1–30 (04-01 → ~05-13) were answered by
GPT-5.5/Codex; days 31–62 by Claude Sonnet subagents (Codex quota ran out). Numbers
below are from `experiments/sim/run2/SCOREBOARD.md` + ledgers. **This is one bull
quarter — treat every edge as regime-conditional until the `sim_report.py` rout-vs-
grind split is run.**

### Regime context (everything depends on this)
SPY 655 → 747 (**+14%**) over the window: April a V-recovery rally off the Iran-risk
lows (+9% in the month), May a grind higher, June a violent chop (mid-month semi
rout, MU/AMD melt-ups, late washout-and-recover). Semis moved 2–3× SPY throughout.
Strongly trending, high-vol bull tape.

### Final standings
| arm | trades | win% | expectancy | P&L | maxDD |
|---|---|---|---|---|---|
| arm0 Control | 97 | 34% | -$159 | **-$15,443** | 16.7% |
| arm1 Coin-Flip | 55 | 47% | +$286 | **+$15,703** | 5.6% |
| arm2 Menus | 2 | 50% | +$946 | +$1,893 | 1.5% |
| arm7 Mirror | 35 | 60% | +$460 | **+$16,097** | 5.8% |
| arm8 Sniper | 0 | — | — | $0 | 0% |
| arm9 Time Traveler | 10 | 20% | -$447 | -$4,470 | 5.9% |
| arm10 Two Rooms | 22 | 50% | +$180 | +$3,956 | 4.3% |

### Headline finding
The factorial ladder's central question resolved cleanly: **arm1 (random direction +
strict harness) beat arm0 (the production LLM system) by ~$31k, and arm7 (invert arm0)
beat it by ~$32k.** Per 00_OVERVIEW.md's own logic, arm1 > arm0 means the LLM's
directional judgment as currently prompted added strictly negative value; arm7 > arm0
means that judgment is invertibly bad. Both edges are plausibly regime artifacts — do
not promote off one bull quarter — but the pre-registered promotion criteria (≥15
trades, better expectancy, no worse DD) are formally met by both arm1 and arm7.

### Bug found and fixed during this review
`events.py:_relevant_events` read macro events under the key `"event"`, but
`backfill_calendar.py` (which built the sim calendars) writes them under `"label"`.
Result: **all 16 CPI/FOMC/NFP dates were silently dropped in every sim run** — on
2026-06-03, two days before NFP, arm8's prompt said "nearest event: none." The macro
half of the sniper's trigger never fired once. Fixed to accept either key (the live
`experiments/calendar.json` uses `"event"`, so both producers are now covered);
regression test added as T11 in `test_backtest.py` (263 pass). Optional follow-up:
standardize `backfill_calendar.py` to emit `"event"` so the two producers agree.

### Per-arm postmortems

**Arm 0 — Control (-$15,443).** Two mechanical pathologies, both fixable:
- *All loss is counter-trend puts.* Puts -$15,434, calls -$9. Arm0 reads red days as
  reversals and buys puts into a +14% tape (June alone: SPY/NVDA/TSM/MU/AVGO puts all
  stopped). Per-ticker, MU +$5.7k was the only green name — the one it traded *with*
  momentum. Fix: code-flag or heavily penalize `buy_put` when the ticker's 5-day AND
  its sector 5-day are both > +2% (force the model to argue past a regime flag).
- *Exit asymmetry inverted by discretion.* Only 8/97 reached +40% TP (+$16.7k) while
  26 hit stops (-$28.1k); the 60 discretionary "decision" exits netted -$4k. The
  close-session "lean toward exits" rule cut winners early while losers rode to the
  -30% stop — reversing the harness's designed +40/-30 edge. Fix: restrict close-
  session `sell_to_close` to thesis-break only (adopt arm10's review-prompt language),
  let mechanical TP/stop run.
- The 0.60/0.72 confidence gates filtered nothing (34% realized win at "0.62–0.76
  stated confidence"). Replace with arm2-style checklists scored in code.

**Arm 1 — Coin-Flip (+$15,703).** The league's most important result. TP avg +$1,870,
stop avg -$1,135: the 40/30 asymmetry held because no discretion interfered, so at 47%
wins (needs >38%) it printed. Calls +$18.0k, puts only -$2.3k — the trending tape
pushed ~half its random entries to +40% fast and stops capped the rest. Caveat: this
is exactly the payoff of asymmetric exits on a trending tape; in a rangebound/down
quarter it bleeds. Improvement: add arm 1b = direction from sign(5-day move) to
separate "harness harvests trend" from "randomness is fine."

**Arm 7 — Mirror (+$16,097, leader).** 60% win fading arm0's entries — near-forced
given arm0's profile (arm0 shorted the rally → arm7 got long it; arm0 chased extended
longs → arm7 faded exhaustion). Confirms "reliable anti-alpha" *in this window*.
Caveats: it only exists relative to arm0 (fix arm0 and this edge evaporates); an open
MU call (+32%) flatters equity. Real value is diagnostic — while arm7 > arm0, arm0's
selection is worse than its own inverse, a live-monitorable indictment.

**Arm 8 — Sniper (0 trades).** Architecture NOT falsified — it never ran, for three
compounding reasons: (1) the events.py label bug above killed all macro windows;
(2) the earnings calendar is intentionally empty (build agent refused hindsight), so
the earnings half never fired either; (3) a calibration doom-loop — the only surviving
trigger (IV-kink) was used 9× in early April for bearish "closes below X" claims
anchored to the Iran dip, the April V-rally settled all 9 wrong (0/9 in the 0.55–0.6
band), and from then on every prompt displayed "your 0.5–0.6 band has 0.0 realized
frequency," so every model rationally passed forever. The feedback loop meant to
improve calibration permanently disabled the arm after one bad week. Fixes, in order:
(a) events.py fix [done]; (b) source hindsight-safe earnings dates AND widen the
universe for window density (the user's instinct — more tickers = more earnings
windows; even the current 17 had NVDA/MU/AVGO/AMD earnings in-window, just unsourced);
(c) decay the calibration window (last ~20 settles, not all-time) and after N
consecutive passes reframe the prompt as a directional lesson, not an existential one;
(d) promote iv_kink to a first-class event type since it was the de facto only trigger.

**Arm 9 — Time Traveler (-$4,470).** Quantitative grounding as built made things
*worse* than arm0 (-$447/trade vs -$159). All 10 trades calls, 8 stopped. Failure mode
visible in its logs: tiny-n base rates (`n=5`, 75% win) from a 41-session warm-up
sliced into ~16 signature buckets = multiple-comparison noise, treated as evidence;
and the `MOVE_BIG` component made it enter *after* large moves (buying INTC/NVDA/MU
calls at local exhaustion), where the -30% stop on high-IV premium gets tagged by
normal mean-reversion. Its own prompts said "small n = weak evidence" and it traded
anyway. Fixes: require n≥20 decided outcomes before a base rate is tradable (hard PASS
in code below that); use a Wilson lower bound not raw win%; score signatures on
stop/TP-adjusted expectancy not win rate; add a chase guard (no entry in the direction
of a same-day move exceeding the expected move); grow the archive to ~1 year.

**Arm 10 — Two Rooms (+$3,956).** Positive expectancy, sane selectivity (22/86
decisions traded, 60 passes, 4 fill-rejected), avg win +$1,523 vs avg loss -$1,163 —
the agreement gate did filter junk. BUT it ran claude+claude all quarter (Codex died
before any room-B flip), so it measured *same-model consistency*, not cross-model
agreement — which is why it traded 10× more than arm2. The core hypothesis is
untested. Fixes: restore a genuinely different room-B model (dispatch pattern exists);
log/score agreement-strength splits (hypothesis to verify: strong+strong beats
lean+lean); port its "exit only on thesis break" review language to arm0.

**Arm 2 — Menus (2 trades).** Not selective — starved. The "specific named catalyst"
checklist item almost never passed because the snapshot news feed is generic Benzinga
macro noise (same ~8 headlines pasted under every ticker); 60/62 decisions were PASS
citing exactly that. Two trades is no evidence either way. Fix the input, not the arm:
filter headlines to ticker-named-in-title, let quantitative catalysts (IV kink, volume
anomaly, sector-relative gap) satisfy the catalyst checkbox. Target ~1 trade per 2–3
sessions or it can never reach the 15-trade promotion bar.

### Cross-cutting
- **Arms are not independent samples.** The shared screener funnels every arm into the
  same candidates: MU 260702C01260000 stopped in arm1, arm9, AND arm10 on the same day
  for -$1,867 each. The pending `sim_report.py` paired bootstrap must pair **by day**.
- **Confounds to keep honest:** mid-run model swap (gpt-5.5 days 1–30, sonnet 31–62)
  inside every LLM arm; V3 fill realism unvalidated (open-session snapshots ~33%
  traded-mid); single bull quarter.
- Monthly P&L shows the regime dependence starkly — arm7 by month: Apr -$3.3k, May
  +$2.6k, Jun +$16.8k (its edge is almost entirely June's chop); arm1: Apr +$7.2k, May
  -$3.9k, Jun +$12.4k. Neither is a smooth curve.

### Regime split (added 2026-07-09, from `sim_report.py`)
Days classified by SPY trailing-5d return: ROUT ≤ -2% (13 days), RALLY ≥ +2% (18),
CHOP otherwise (72 — dominates the window). Trade attributed to its exit-date regime.
Total P&L by (arm × regime):

| arm | ROUT | CHOP | RALLY | reads as |
|---|---|---|---|---|
| arm0 | -$622 (4) | **-$13,972** (61) | -$849 (32) | loses in all three; loss concentrated in chop |
| arm1 | +$6,373 (8) | +$11,262 (30) | -$1,932 (17) | **profits in 2 of 3 regimes** (ROUT+CHOP) |
| arm7 | +$6,720 (3) | +$11,331 (18) | -$1,954 (14) | **profits in 2 of 3 regimes** (ROUT+CHOP) |
| arm9 | -$780 (1) | -$6,803 (6) | +$3,113 (3) | one-regime (only RALLY, thin) |
| arm10 | +$7,010 (5) | -$2,117 (15) | -$937 (2) | **one-regime — all edge is 5 ROUT trades** |

Refines the earlier monthly read: arm1/arm7's edge is **ROUT + CHOP**, not "just June"
— a stronger result than the month view suggested, but both bleed in clean rallies
(the RALLY column) because asymmetric exits on non-directional entries give profits
back when the tape only goes up. **arm10's positive P&L is entirely 5 ROUT trades** —
do not read its +$3,956 as robust. Paired weekly bootstrap vs arm0: only **arm1
(+$31,146 total, 90% CI [+449, +4002]) and arm7 (+$31,540, CI [+200, +4294])** have CIs
strictly above zero. arm10's CI [-22, +2869] just straddles zero. arm8's paired
"+$15,443" is an artifact — it made 0 trades, so its "delta" is just arm0's avoided
losses, not alpha.

### Action items (priority order)
1. [done] Fix events.py label/event key bug; add regression test.
2. [done] `sim_report.py` — paired weekly arm-vs-arm0 bootstrap + rout/chop/rally
   regime split + promotion verdict. Findings above. Only arm1/arm7 beat arm0 with CI
   clear of zero; both are multi-regime but lose in clean rallies.
3. Re-run arm8 in a fresh sim now that macro windows fire — first real test of the
   sniper architecture.
4. Source hindsight-safe earnings dates + widen the universe (arm8 window density).
5. arm9 base-rate hardening (n≥20, Wilson bound, chase guard).
6. Live arm0: adopt arm10's thesis-break-only close rule; add counter-trend put guard.

---

## Week 1 live league review (2026-07-06 → 2026-07-10, written 2026-07-13)

Week 1 of 4 before the culling checkpoint — no culling applies yet (needs min 8 closed
trades per arm; only arm0 clears that bar). Leader: **arm7** (mirror) at $103,992
equity, 2/2 TPs (SOXX +$1,191, AMD +$2,801) — early live data already tracks the
backtest finding that fading arm0 outperforms it. **arm1** (coin-flip) is second at
$100,666 (AVGO TP +$1,210, LRCX SL -$780, net +$430). **arm10** (two rooms, still
claude+claude, no Gemini) and **arm1b** (trend forward-test) each took one stop-loss
this week — ON call -$1,428 and ARM call -$765 respectively — too little data (n=1
each) to read as signal. **arm2/arm8/arm9** logged zero trades again, consistent with
known starvation causes already diagnosed in the backtest review (generic news
defeats arm2's catalyst checklist; arm8 has no earnings windows; arm9 untouched).
**Bug found:** `scoreboard.py`'s arm0 fallback (state/portfolio.json path, lines
70-83) updates realized P&L/trade-count/win stats but never recomputes `equity` — the
row shows a hardcoded $100,000 regardless of arm0's actual -$1,343 season P&L across
46 trades. Needs `equity = STARTING_CASH + realized_pnl` added to that branch before
arm0's equity/maxDD columns can be trusted. `calendar.json`: no per-ticker earnings
dates could be confidently sourced from this week's shared news pool (headlines were
generic sector/macro noise, not per-ticker earnings previews), so left blank rather
than guessed; existing CPI (07-15)/FOMC(07-28)/NFP(08-07) entries already cover the
next 4 weeks and needed no changes. `run_log.jsonl` shows zero live-league failures
this week — the 16 logged failures are all older sim/backtest-validation tooling
issues from 07-05–07-07, unrelated to this week's OPEN/CLOSE sessions.

---
