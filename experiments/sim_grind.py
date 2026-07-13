"""Grind the scored-window day loop day-by-day, answering prompts via Codex/GPT-5.5.

Ties sim_day.py (phase driver) and sim_dispatch.py (Codex answerer) into one
sequential loop over a date range. Days MUST run in order — ledgers, decision
history, Arm 9's base-rate archive and Arm 8's beliefs all feed forward
(03_BACKTEST.md section 6), so a corrupted day poisons everything after it. Hence:
if any phase or any Codex dispatch fails, the loop STOPS immediately rather than
applying a day with missing responses.

Resumable: a day whose arm0 close decisions already exist is skipped; a partially
answered day resumes cleanly because build/apply are idempotent (has_decision) and
dispatch only answers prompts whose response file is absent.

Usage:
  python experiments/sim_grind.py --run run2 --start 2026-04-01 --end 2026-06-30
  python experiments/sim_grind.py --run run2 --start 2026-04-01 --end 2026-04-03 --workers 4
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
import subprocess
import time
from datetime import datetime

import bt_common

PROGRESS_LOG = os.path.join(_HERE, "sim", "DAYLOOP_PROGRESS.md")
MASTER = os.path.join(_HERE, "sim", "snapshots_master")


def _trading_days(start: str, end: str) -> list[str]:
    """Dates in [start, end] that have BOTH an open and close master snapshot."""
    days = []
    for p in globmod.glob(os.path.join(MASTER, "*_open.json")):
        m = re.match(r"(\d{4}-\d{2}-\d{2})_open\.json$", os.path.basename(p))
        if not m:
            continue
        d = m.group(1)
        if start <= d <= end and os.path.exists(
                os.path.join(MASTER, f"{d}_close.json")):
            days.append(d)
    return sorted(days)


def _day_done(run_id: str, date: str) -> bool:
    dd = os.path.join(bt_common.sim_run_dir(run_id), "arms", "arm0", "decisions")
    if not os.path.isdir(dd):
        return False
    prefix = f"{date}_close_"
    return any(fn.startswith(prefix) for fn in os.listdir(dd))


def _sh(*args: str, timeout: int = 900) -> tuple[bool, str]:
    """Run a child python/dispatch step; return (ok, tail-of-output)."""
    proc = subprocess.run([sys.executable, *args], cwd=_ROOT,
                          capture_output=True, text=True, timeout=timeout)
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0, out


def _log(line: str) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{stamp}] {line}", flush=True)
    with open(PROGRESS_LOG, "a", encoding="utf-8") as f:
        f.write(f"- {datetime.now():%Y-%m-%d %H:%M} {line}\n")


def _phase(run_id: str, date: str, phase: str) -> bool:
    ok, out = _sh(os.path.join(_HERE, "sim_day.py"),
                  "--date", date, "--run", run_id, "--phase", phase)
    if not ok:
        _log(f"{date} FAILED phase {phase}\n```\n{out[-1500:]}\n```")
    return ok


def _dispatch(run_id: str, date: str, session: str, workers: int) -> bool:
    ok, out = _sh(os.path.join(_HERE, "sim_dispatch.py"),
                  "--run", run_id, "--date", date, "--session", session,
                  "--workers", str(workers), timeout=1800)
    if not ok:
        _log(f"{date} {session} DISPATCH FAILED\n```\n{out[-1200:]}\n```")
    return ok


def run_day(run_id: str, date: str, workers: int) -> bool:
    t0 = time.time()
    steps = [
        ("phase", "open-code"),
        ("dispatch", "open"),
        ("phase", "open-apply"),
        ("phase", "close-code"),
        ("dispatch", "close"),
        ("phase", "close-apply"),
    ]
    for kind, name in steps:
        ok = (_phase(run_id, date, name) if kind == "phase"
              else _dispatch(run_id, date, name, workers))
        if not ok:
            return False
    _log(f"{date} DONE ({time.time() - t0:.0f}s)")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Grind the scored-window day loop via Codex")
    ap.add_argument("--run", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()

    days = _trading_days(args.start, args.end)
    if not days:
        _log(f"no trading days with master snapshots in [{args.start}, {args.end}]")
        return 1

    _log(f"grind START run={args.run} {args.start}..{args.end} "
         f"({len(days)} trading days, workers={args.workers})")
    done = skipped = 0
    for i, date in enumerate(days, 1):
        if _day_done(args.run, date):
            skipped += 1
            print(f"  ({i}/{len(days)}) {date} already done — skip", flush=True)
            continue
        print(f"  ({i}/{len(days)}) {date} ...", flush=True)
        if not run_day(args.run, date, args.workers):
            _log(f"grind STOPPED at {date} ({done} completed, {skipped} skipped this run). "
                 "Fix, then rerun same command to resume.")
            return 2
        done += 1
    _log(f"grind COMPLETE run={args.run}: {done} ran, {skipped} skipped, "
         f"{len(days)} total in range")
    return 0


if __name__ == "__main__":
    sys.exit(main())
