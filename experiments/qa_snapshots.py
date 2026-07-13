"""QA sweep over a directory of rebuilt snapshots — the bulk-build acceptance check.

Run after rebuild_snapshot.py bulk builds (design/03_BACKTEST.md; used by
gpt_instructions.md Phase 3). Pure local reads, no API calls.

Usage: python experiments/qa_snapshots.py --dir experiments/sim/snapshots_master
Exit 0 = all checks pass; exit 1 = problems found (listed).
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
from datetime import timedelta

import common
import bt_common

MIN_TICKERS = 15          # 17 in universe; KLAC-style chain gaps tolerated
# Traded-mid floor is per SESSION: at a 9:31 open cutoff most contracts have not
# printed yet today, so open snapshots are legitimately dominated by 'derived'
# (yesterday's IV repriced at today's underlying — the designed mechanism).
# Close snapshots have a full day of prints and must be trade-dominated.
MIN_TRADED_FRACTION = {"open": 0.15, "close": 0.60}
MIN_MARKED_FRACTION = 0.80   # contracts with any mid at all


def qa_file(path: str) -> list[str]:
    problems = []
    snap = common.load_json(path)
    name = os.path.basename(path)
    if snap is None:
        return [f"{name}: unreadable JSON"]
    if not snap.get("meta", {}).get("synthetic_quotes"):
        return [f"{name}: missing meta.synthetic_quotes marker (is this a real snapshot?)"]

    tickers = snap.get("tickers") or {}
    if len(tickers) < MIN_TICKERS:
        problems.append(f"{name}: only {len(tickers)} tickers (< {MIN_TICKERS})")
    if snap.get("vixy") in (None, 0):
        problems.append(f"{name}: VIXY missing")

    n_contracts = n_mid = 0
    for t, td in tickers.items():
        if not td.get("price"):
            problems.append(f"{name}: {t} has no price")
        if len(td.get("daily_bars") or []) < 4:
            problems.append(f"{name}: {t} has {len(td.get('daily_bars') or [])} daily bars (< 4)")
        for cname, ch in (td.get("chains") or {}).items():
            for c in ch.get("contracts", []):
                n_contracts += 1
                if c.get("mid") is not None:
                    n_mid += 1

    if n_contracts == 0:
        problems.append(f"{name}: zero contracts across all chains")
    else:
        marked = n_mid / n_contracts
        if marked < MIN_MARKED_FRACTION:
            problems.append(f"{name}: only {marked:.0%} of contracts have mids "
                            f"(< {MIN_MARKED_FRACTION:.0%})")

    m = snap.get("meta", {})
    srcs = {k[8:]: v for k, v in m.items() if k.startswith("mid_src_")}
    total_src = sum(srcs.values())
    if total_src:
        session = snap.get("session", "close")
        floor = MIN_TRADED_FRACTION.get(session, MIN_TRADED_FRACTION["close"])
        traded = srcs.get("traded", 0) / total_src
        if traded < floor:
            problems.append(f"{name}: traded-mid fraction {traded:.0%} "
                            f"(< {floor:.0%} for {session}) srcs={srcs}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description="QA sweep over rebuilt snapshots")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--expect-range", default=None,
                    help="YYYY-MM-DD:YYYY-MM-DD — also verify every weekday "
                         "(minus 2026 market holidays) has open+close files")
    args = ap.parse_args()

    pat = re.compile(r"^(\d{4}-\d{2}-\d{2})_(open|close)\.json$")
    files = sorted(f for f in os.listdir(args.dir) if pat.match(f))
    print(f"QA over {len(files)} snapshots in {args.dir}")

    problems = []
    for fn in files:
        problems.extend(qa_file(os.path.join(args.dir, fn)))

    if args.expect_range:
        lo_s, hi_s = args.expect_range.split(":")
        d, hi = common.parse_date(lo_s), common.parse_date(hi_s)
        have = {fn for fn in files}
        while d <= hi:
            if d.weekday() < 5 and d not in bt_common.MARKET_HOLIDAYS_2026:
                for sess in ("open", "close"):
                    fn = f"{d.strftime('%Y-%m-%d')}_{sess}.json"
                    if fn not in have:
                        problems.append(f"MISSING: {fn}")
            d += timedelta(days=1)

    for p in problems:
        print("  PROBLEM:", p)
    verdict = "PASS" if not problems else f"FAIL ({len(problems)} problems)"
    print(f"\nQA verdict: {verdict}")
    common.log_run("qa_snapshots.py", sys.argv[1:], not problems,
                   f"{len(files)} files, {len(problems)} problems")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
