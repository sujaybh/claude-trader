"""Backfill calendar.json for the backtest window WITHOUT hindsight leakage.

Spec: experiments/design/03_BACKTEST.md section 5.2.
- Macro dates (CPI/FOMC/NFP): public schedules known far in advance -> the static
  table below covers the 2026 backtest window; extend as needed.
- Earnings dates: extracted from the rebuilt snapshots' OWN news headlines (the same
  channel the live weekend session uses). SCAFFOLD: this script lists candidate
  headlines; a Claude weekend-style session confirms dates and writes them.

Usage: python experiments/backfill_calendar.py --run pilot1 [--apply-macro]
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import re

import bt_common
import common

# 2026 macro schedule (ex-ante public). Format: (date, label)
MACRO_2026 = [
    ("2026-02-11", "CPI"), ("2026-03-11", "CPI"), ("2026-04-10", "CPI"),
    ("2026-05-12", "CPI"), ("2026-06-10", "CPI"), ("2026-07-14", "CPI"),
    ("2026-01-28", "FOMC"), ("2026-03-18", "FOMC"), ("2026-04-29", "FOMC"),
    ("2026-06-17", "FOMC"),
    ("2026-02-06", "NFP"), ("2026-03-06", "NFP"), ("2026-04-03", "NFP"),
    ("2026-05-08", "NFP"), ("2026-06-05", "NFP"), ("2026-07-02", "NFP"),
]
# NOTE: verify these against a public 2026 schedule before the bulk run — they are
# scaffold values. Wrong macro dates bias Arm 8 (event gating) and Arm 2's checklist.

_EARNINGS_RE = re.compile(r"earnings|reports? (q[1-4]|quarterly)|results", re.I)


def main() -> int:
    ap = argparse.ArgumentParser(description="Backfill sim calendar (macro + earnings candidates)")
    ap.add_argument("--run", required=True)
    ap.add_argument("--apply-macro", action="store_true",
                    help="write MACRO_2026 into the sim calendar.json")
    args = ap.parse_args()

    run_dir = bt_common.sim_run_dir(args.run)
    cal_path = os.path.join(run_dir, "calendar.json")
    cal = common.load_json(cal_path, {"earnings": {}, "macro": []})

    if args.apply_macro:
        have = {(m.get("date"), m.get("label")) for m in cal["macro"]}
        for date, label in MACRO_2026:
            if (date, label) not in have:
                cal["macro"].append({"date": date, "label": label})
        cal["macro"].sort(key=lambda m: m["date"])
        common.save_json(cal_path, cal)
        print(f"macro: {len(cal['macro'])} entries -> {cal_path}")

    # Earnings candidates: scan the run's snapshots for earnings-ish headlines.
    snaps_dir = os.path.join(run_dir, "snapshots")
    hits = 0
    if os.path.isdir(snaps_dir):
        for fn in sorted(os.listdir(snaps_dir)):
            snap = common.load_json(os.path.join(snaps_dir, fn))
            if not snap:
                continue
            for ticker, tdata in (snap.get("tickers") or {}).items():
                for n in tdata.get("news") or []:
                    if _EARNINGS_RE.search(n.get("headline", "")):
                        print(f"  {snap['date']} {ticker}: {n['headline'][:100]}")
                        hits += 1
    print(f"\n{hits} earnings-candidate headlines. TODO: a weekend-style Claude "
          "session reads these and writes confirmed dates into the sim calendar "
          "(only ex-ante-knowable dates — see design doc section 5.2).")
    common.log_run("backfill_calendar.py", sys.argv[1:], True, f"hits={hits}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
