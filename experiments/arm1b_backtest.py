"""Isolated backtest of Arm 1b (trend harness) over the run2 scored window.

Arm 1b is pure code, so it needs no LLM subagents — just walk the master snapshots
day by day, open at each open session, and let fast_clock.py manage stops/TPs/expiry.
Runs in its own sim tree (default run id 'arm1b_bt') so it never touches run2. Because
it reads the SAME master snapshots and the SAME screener as run2's Arm 1, a 1-vs-1b
comparison isolates exactly the trend tilt.

Usage:
  python experiments/arm1b_backtest.py                       # full window + report
  python experiments/arm1b_backtest.py --start 2026-04-01 --end 2026-06-30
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
import re
import shutil
import subprocess

import bt_common
import common
import sim_report

MASTER = os.path.join(_HERE, "sim", "snapshots_master")


def _trading_days(start: str, end: str) -> list[str]:
    days = []
    for p in globmod.glob(os.path.join(MASTER, "*_open.json")):
        m = re.match(r"(\d{4}-\d{2}-\d{2})_open\.json$", os.path.basename(p))
        if m and start <= m.group(1) <= end and os.path.exists(
                os.path.join(MASTER, f"{m.group(1)}_close.json")):
            days.append(m.group(1))
    return sorted(days)


def _stage(run_id: str, date: str, session: str) -> str:
    snaps = os.path.join(bt_common.sim_run_dir(run_id), "snapshots")
    os.makedirs(snaps, exist_ok=True)
    dst = os.path.join(snaps, f"{date}_{session}.json")
    shutil.copy2(os.path.join(MASTER, f"{date}_{session}.json"), dst)
    return dst


def _run(run_id: str, script: str, *args: str) -> None:
    env = bt_common.sim_env(run_id)
    env["LEAGUE_EXTRA_ARMS"] = "arm1b"   # so fast_clock manages arm1b's book
    rc = subprocess.call([sys.executable, os.path.join(_HERE, script), *args],
                         cwd=_ROOT, env=env)
    if rc != 0:
        raise SystemExit(f"{script} exited {rc}")


def run_backtest(run_id: str, start: str, end: str) -> None:
    days = _trading_days(start, end)
    if not days:
        raise SystemExit(f"no master snapshots in [{start}, {end}]")
    print(f"arm1b backtest: {len(days)} trading days {days[0]}..{days[-1]} "
          f"(run {run_id})\n")
    for i, date in enumerate(days, 1):
        op = _stage(run_id, date, "open")
        _run(run_id, "screener.py", "--snapshot", op, "--top", "5")
        _run(run_id, "arm1b_trend.py", "--snapshot", op)
        _run(run_id, "fast_clock.py", "--snapshot", op)
        cp = _stage(run_id, date, "close")
        _run(run_id, "fast_clock.py", "--snapshot", cp)
        if i % 10 == 0 or i == len(days):
            print(f"  ...{i}/{len(days)} days done ({date})")
    print()


def _score(run_dir: str, arm: str) -> dict:
    led = common.load_json(os.path.join(run_dir, "arms", arm, "ledger.json")) or {}
    pnls = [t["pnl"] for t in led.get("closed", [])]
    mean, lo, hi = sim_report.expectancy_ci(pnls, 10000)
    curve = led.get("equity_curve", [])
    return {"n": len(pnls), "exp": mean, "lo": lo, "hi": hi,
            "win": (sum(1 for p in pnls if p > 0) / len(pnls) if pnls else 0.0),
            "mdd": sim_report.max_drawdown(curve),
            "eq": (curve[-1]["equity"] if curve else led.get("cash")),
            "pnl_total": sum(pnls), "closed": led.get("closed", [])}


def report(run_id: str) -> None:
    bt = _score(bt_common.sim_run_dir(run_id), "arm1b")
    a1 = _score(bt_common.sim_run_dir("run2"), "arm1")
    print("== Arm 1b (trend) vs Arm 1 (coin-flip), identical tape ==\n")
    print(f"{'arm':<8}{'trades':>7}{'win%':>6}{'expectancy':>12}{'90% CI':>20}"
          f"{'maxDD':>9}{'totalP&L':>11}{'equity':>11}")
    for name, s in [("arm1b", bt), ("arm1", a1)]:
        ci = f"[{s['lo']:+.0f}, {s['hi']:+.0f}]" if s["lo"] is not None else "(n<5)"
        print(f"{name:<8}{s['n']:>7}{s['win']:>6.0%}"
              f"{(s['exp'] or 0):>12.2f}{ci:>20}{s['mdd']:>9.0f}"
              f"{s['pnl_total']:>+11,.0f}{(s['eq'] or 0):>11,.0f}")
    # Regime split for arm1b (the whole point — does the trend tilt fix the RALLY hole?)
    regime = sim_report.spy_regime_by_date()
    if regime:
        order = ["ROUT", "CHOP", "RALLY"]
        print("\n   arm1b P&L by regime (compare to arm1 in POSTMORTEMS):")
        buckets = {r: [0, 0.0] for r in order}
        for t in bt["closed"]:
            r = regime.get(sim_report._trade_date(t))
            if r in buckets:
                buckets[r][0] += 1
                buckets[r][1] += t["pnl"]
        print("   " + "  ".join(f"{r}={buckets[r][0]}/{buckets[r][1]:+,.0f}"
                                for r in order))
    print()


def main() -> int:
    ap = argparse.ArgumentParser(description="Backtest Arm 1b (trend harness)")
    ap.add_argument("--run", default="arm1b_bt")
    ap.add_argument("--start", default="2026-04-01")
    ap.add_argument("--end", default="2026-06-30")
    ap.add_argument("--report-only", action="store_true",
                    help="skip the walk, just re-score an existing run")
    args = ap.parse_args()
    if not args.report_only:
        # fresh tree so re-runs are clean
        rd = bt_common.sim_run_dir(args.run)
        for sub in ("arms", "snapshots"):
            shutil.rmtree(os.path.join(rd, sub), ignore_errors=True)
        run_backtest(args.run, args.start, args.end)
    report(args.run)
    common.log_run("arm1b_backtest.py", sys.argv[1:], True, args.run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
