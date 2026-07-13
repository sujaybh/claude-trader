"""Backtest scoring report — scoreboard.py plus what bulk history makes possible.

Spec: experiments/design/03_BACKTEST.md section 8. Implements: expectancy + bootstrap
CIs, arm-vs-arm0 paired weekly deltas, regime splits (rout/chop/rally by SPY trailing
return), and the pre-registered promotion verdict.

Usage: python experiments/sim_report.py --run run2 [--bootstrap 10000]
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import glob as globmod
import random
import re
import statistics
from datetime import date

import bt_common
import common


ARMS = ["arm0", "arm1", "arm2", "arm7", "arm8", "arm9", "arm10"]
SNAPSHOT_MASTER = os.path.join(_HERE, "sim", "snapshots_master")

# Regime thresholds on SPY's trailing 5-trading-day return (fraction).
ROUT_MAX = -0.02      # trailing 5d <= -2%  -> risk-off / rout
RALLY_MIN = 0.02      # trailing 5d >= +2%  -> rally
# anything in between -> chop


def _load_ledger(run_dir: str, arm: str) -> dict | None:
    return common.load_json(os.path.join(run_dir, "arms", arm, "ledger.json"))


# ── Bootstrap + drawdown ─────────────────────────────────────────────────────

def expectancy_ci(pnls: list[float], n_boot: int, seed: int = 7) -> tuple:
    """(mean, lo90, hi90) via bootstrap; (mean, None, None) with < 5 trades."""
    if not pnls:
        return None, None, None
    mean = statistics.mean(pnls)
    if len(pnls) < 5:
        return mean, None, None
    rng = random.Random(seed)
    means = sorted(statistics.mean(rng.choices(pnls, k=len(pnls)))
                   for _ in range(n_boot))
    return mean, means[int(0.05 * n_boot)], means[int(0.95 * n_boot)]


def paired_delta_ci(deltas: list[float], n_boot: int, seed: int = 11) -> tuple:
    """Bootstrap the mean of per-week (arm - arm0) P&L deltas. (mean, lo, hi).
    A 90% CI strictly above 0 means the arm reliably beats arm0 on the same tape."""
    if len(deltas) < 3:
        return (statistics.mean(deltas) if deltas else 0.0), None, None
    rng = random.Random(seed)
    means = sorted(statistics.mean(rng.choices(deltas, k=len(deltas)))
                   for _ in range(n_boot))
    return statistics.mean(deltas), means[int(0.05 * n_boot)], means[int(0.95 * n_boot)]


def max_drawdown(curve: list[dict]) -> float:
    peak, mdd = float("-inf"), 0.0
    for pt in curve:
        peak = max(peak, pt["equity"])
        mdd = max(mdd, peak - pt["equity"])
    return round(mdd, 2)


# ── Regime classification from SPY's own path ────────────────────────────────

def _iso_week(date_str: str) -> str:
    y, m, d = (int(x) for x in date_str.split("-"))
    iso = date(y, m, d).isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def spy_regime_by_date() -> dict:
    """date_str -> 'ROUT' | 'CHOP' | 'RALLY' from SPY's trailing 5-trading-day
    return, read off the master close snapshots. Empty dict if snapshots absent."""
    prices = {}
    for p in globmod.glob(os.path.join(SNAPSHOT_MASTER, "*_close.json")):
        m = re.match(r"(\d{4}-\d{2}-\d{2})_close\.json$", os.path.basename(p))
        if not m:
            continue
        snap = common.load_json(p) or {}
        px = ((snap.get("tickers") or {}).get("SPY") or {}).get("price")
        if px:
            prices[m.group(1)] = px
    dates = sorted(prices)
    regime = {}
    for i, d in enumerate(dates):
        if i < 5:
            regime[d] = "CHOP"          # not enough history to classify
            continue
        trailing = prices[d] / prices[dates[i - 5]] - 1.0
        regime[d] = ("ROUT" if trailing <= ROUT_MAX
                     else "RALLY" if trailing >= RALLY_MIN else "CHOP")
    return regime


def _trade_date(t: dict) -> str:
    """Attribute a closed trade to when its P&L was realized (exit)."""
    return t.get("exit_date") or t.get("mark_date") or t.get("entry_date") or ""


# ── Report sections ──────────────────────────────────────────────────────────

def _fmt_ci(lo, hi) -> str:
    return f"[{lo:+.0f}, {hi:+.0f}]" if lo is not None else "(n<5)"


def summary_table(run_dir, n_boot):
    print("== Per-arm summary (expectancy is the primary metric, not win%) ==\n")
    print(f"{'arm':<7}{'trades':>7}{'win%':>6}{'expectancy':>12}"
          f"{'90% CI':>20}{'maxDD':>10}{'equity':>12}")
    rows = {}
    for arm in ARMS:
        led = _load_ledger(run_dir, arm)
        if led is None:
            print(f"{arm:<7}{'-':>7}")
            continue
        pnls = [p["pnl"] for p in led.get("closed", [])]
        mean, lo, hi = expectancy_ci(pnls, n_boot)
        wins = sum(1 for p in pnls if p > 0)
        curve = led.get("equity_curve", [])
        eq = curve[-1]["equity"] if curve else led.get("cash")
        mdd = max_drawdown(curve)
        rows[arm] = {"n": len(pnls), "exp": mean, "mdd": mdd,
                     "win": (wins / len(pnls) if pnls else 0.0)}
        print(f"{arm:<7}{len(pnls):>7}{(rows[arm]['win']):>6.0%}"
              f"{(mean if mean is not None else 0):>12.2f}{_fmt_ci(lo, hi):>20}"
              f"{mdd:>10.0f}{(eq or 0):>12,.0f}")
    print()
    return rows


def paired_vs_arm0(run_dir, n_boot):
    print("== Paired weekly P&L vs arm0 (same tape; CI>0 => reliably beats arm0) ==\n")
    # week -> pnl, per arm
    weekly = {}
    for arm in ARMS:
        led = _load_ledger(run_dir, arm)
        wk = {}
        for t in (led or {}).get("closed", []):
            d = _trade_date(t)
            if d:
                wk[_iso_week(d)] = wk.get(_iso_week(d), 0.0) + t["pnl"]
        weekly[arm] = wk
    base = weekly.get("arm0", {})
    weeks = sorted(set().union(*[set(w) for w in weekly.values()]) if weekly else [])
    print(f"{'arm':<7}{'mean wk delta':>15}{'total delta':>14}{'90% CI':>22}{'verdict':>12}")
    for arm in ARMS:
        if arm == "arm0":
            continue
        deltas = [weekly[arm].get(w, 0.0) - base.get(w, 0.0) for w in weeks]
        mean, lo, hi = paired_delta_ci(deltas, n_boot)
        total = sum(deltas)
        if lo is None:
            verdict = "n<3wk"
        elif lo > 0:
            verdict = "BEATS"
        elif hi < 0:
            verdict = "LOSES"
        else:
            verdict = "tie"
        print(f"{arm:<7}{mean:>15,.0f}{total:>14,.0f}{_fmt_ci(lo, hi):>22}{verdict:>12}")
    print()


def regime_split(run_dir):
    regime = spy_regime_by_date()
    if not regime:
        print("== Regime split == (skipped: no master snapshots for SPY)\n")
        return
    # Count trading days per regime for context.
    day_counts = {}
    for r in regime.values():
        day_counts[r] = day_counts.get(r, 0) + 1
    print("== Regime split by SPY trailing-5d return "
          f"(ROUT<={ROUT_MAX:+.0%}, RALLY>={RALLY_MIN:+.0%}) ==")
    print(f"   trading days: " + "  ".join(f"{k}={v}" for k, v in
                                           sorted(day_counts.items())) + "\n")
    order = ["ROUT", "CHOP", "RALLY"]
    print(f"{'arm':<7}" + "".join(f"{r+' n/P&L':>18}" for r in order))
    for arm in ARMS:
        led = _load_ledger(run_dir, arm)
        buckets = {r: [0, 0.0] for r in order}
        for t in (led or {}).get("closed", []):
            r = regime.get(_trade_date(t))
            if r in buckets:
                buckets[r][0] += 1
                buckets[r][1] += t["pnl"]
        cells = "".join(f"{str(buckets[r][0])+'/'+format(buckets[r][1], '+,.0f'):>18}"
                        for r in order)
        print(f"{arm:<7}{cells}")
    print("\n   (trade attributed to the regime on its EXIT date; short-DTE books so "
          "entry usually shares it)\n")


def promotion_verdict(rows):
    print("== Pre-registered promotion test vs arm0 (>=15 trades, better expectancy, "
          "no worse maxDD) ==\n")
    base = rows.get("arm0")
    if not base or base.get("exp") is None:
        print("   arm0 missing — cannot evaluate.\n")
        return
    for arm in ARMS:
        if arm == "arm0" or arm not in rows:
            continue
        r = rows[arm]
        if r["exp"] is None:
            continue
        checks = {
            "n>=15": r["n"] >= 15,
            "exp>arm0": r["exp"] > base["exp"],
            "DD<=arm0": r["mdd"] <= base["mdd"],
        }
        ok = all(checks.values())
        detail = " ".join(f"{k}={'Y' if v else 'N'}" for k, v in checks.items())
        print(f"   {arm:<6} {'ELIGIBLE' if ok else 'no':<9} {detail}")
    print("\n   NOTE: eligibility is necessary, not sufficient. One bull quarter of "
          "simulated fills;\n   read the regime split above before promoting — an arm "
          "that only wins in one\n   regime is not robust. arm7 is parasitic on arm0 "
          "(fix arm0 and its edge vanishes).\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="Backtest per-arm scoring report")
    ap.add_argument("--run", required=True)
    ap.add_argument("--bootstrap", type=int, default=10000)
    args = ap.parse_args()

    run_dir = bt_common.sim_run_dir(args.run)
    print(f"sim report — run {args.run}\n")
    rows = summary_table(run_dir, args.bootstrap)
    paired_vs_arm0(run_dir, args.bootstrap)
    regime_split(run_dir)
    promotion_verdict(rows)

    # Decision-variance probe (section 8 item 5) stays a separate manual re-run
    # of a fixed week x3; not part of this single-run report.
    common.log_run("sim_report.py", sys.argv[1:], True, args.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
