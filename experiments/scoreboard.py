"""Reads every arm's ledger and writes experiments/SCOREBOARD.md.

Spec: experiments/design/01_FOUNDATION.md section 7.
Arm 0 fallback: if its ledger has no closed trades, stats come from state/portfolio.json.
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
from datetime import datetime

import common

ALL_ARMS = ["arm0", "arm1", "arm2", "arm7", "arm8", "arm9", "arm10"]
# Show opt-in candidate arms (e.g. arm1b) too, matching fast_clock's LEAGUE_EXTRA_ARMS
# hook so the scoreboard and the clock always cover the same books.
for _extra in (os.environ.get("LEAGUE_EXTRA_ARMS") or "").split(","):
    _extra = _extra.strip()
    if _extra and _extra not in ALL_ARMS:
        ALL_ARMS.append(_extra)
# Write into DATA_ROOT so sim runs (LEAGUE_DATA_DIR set) keep their scoreboard inside
# the isolated tree; live runs still land in experiments/SCOREBOARD.md.
SCOREBOARD_MD = os.path.join(common.DATA_ROOT, "SCOREBOARD.md")


def _max_drawdown_pct(curve: list[dict]) -> float:
    peak, max_dd = None, 0.0
    for pt in curve:
        eq = pt["equity"]
        if peak is None or eq > peak:
            peak = eq
        elif peak > 0:
            max_dd = max(max_dd, (peak - eq) / peak)
    return max_dd * 100


def _arm_row(arm: str) -> dict:
    led = common.load_json(os.path.join(common.ARMS_DIR, arm, "ledger.json"))
    if led is None:
        led = {"cash": common.STARTING_CASH, "positions": [], "closed": [],
               "equity_curve": []}
    closed = led["closed"]
    wins = [c for c in closed if c["pnl"] > 0]
    total_pnl = sum(c["pnl"] for c in closed)
    n = len(closed)
    equity = (led["equity_curve"][-1]["equity"] if led["equity_curve"]
              else led["cash"] + sum(p.get("mark", 0) * 100 * p["qty"] for p in led["positions"]))
    row = {
        "arm": arm, "closed": n, "wins": len(wins),
        "win_pct": (len(wins) / n * 100) if n else 0.0,
        "expectancy": (total_pnl / n) if n else 0.0,
        "total_pnl": total_pnl,
        "equity": equity,
        "max_dd_pct": _max_drawdown_pct(led["equity_curve"]),
        "open": len(led["positions"]),
        "note": "",
        "closed_trades": closed,
    }

    # Arm 0 fallback: real paper account stats from state/portfolio.json.
    # Skip in sim mode — there arm0 is a virtual arm with its own ledger, and
    # reading the real portfolio would contaminate the backtest scoreboard.
    if arm == "arm0" and n == 0 and not os.environ.get("LEAGUE_DATA_DIR"):
        pf = common.load_json(os.path.join(common.REPO_ROOT, "state", "portfolio.json"))
        if pf and pf.get("stats"):
            trades = sum(s.get("trade_count", 0) for s in pf["stats"].values())
            wins_n = sum(s.get("win_count", 0) for s in pf["stats"].values())
            pnl = sum(s.get("realized_pnl", 0.0) for s in pf["stats"].values())
            row.update({
                "closed": trades, "wins": wins_n,
                "win_pct": (wins_n / trades * 100) if trades else 0.0,
                "expectancy": (pnl / trades) if trades else 0.0,
                "total_pnl": pnl,
                "open": len(pf.get("positions", [])),
                "note": "from state/portfolio.json (real paper acct)",
            })
    return row


def _arm8_brier() -> str:
    beliefs = common.load_json(os.path.join(common.ARMS_DIR, "arm8", "beliefs.json"))
    if not beliefs:
        return ""
    cal = beliefs.get("calibration") or {}
    n = cal.get("n_settled") or 0
    if not n:
        return "\n## Arm 8 beliefs\n\nNo settled beliefs yet.\n"
    lines = [f"\n## Arm 8 beliefs\n",
             f"Settled: {n}   Mean Brier: {cal.get('brier_mean')}\n"]
    buckets = cal.get("buckets") or {}
    if buckets:
        lines.append("| bucket | n | realized freq |")
        lines.append("|---|---|---|")
        for name, b in sorted(buckets.items()):
            lines.append(f"| {name} | {b.get('n', 0)} | {b.get('freq')} |")
        lines.append("")
    return "\n".join(lines)


def build_scoreboard() -> str:
    rows = [_arm_row(a) for a in ALL_ARMS]
    now = datetime.now(common.ET).strftime("%Y-%m-%d %H:%M ET")

    lines = [f"# League Scoreboard", "", f"Generated: {now}", "",
             "| arm | closed | wins | win% | expectancy $/trade | realized P&L | equity | max DD% | open | note |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(
            f"| {r['arm']} | {r['closed']} | {r['wins']} | {r['win_pct']:.0f}% | "
            f"${r['expectancy']:+,.0f} | ${r['total_pnl']:+,.0f} | ${r['equity']:,.0f} | "
            f"{r['max_dd_pct']:.1f}% | {r['open']} | {r['note']} |")

    all_closed = []
    for r in rows:
        for c in r["closed_trades"]:
            all_closed.append({**c, "arm": r["arm"]})
    all_closed.sort(key=lambda c: c.get("exit_date") or "", reverse=True)

    lines += ["", "## Last 10 closed trades", ""]
    if all_closed:
        lines += ["| date | arm | occ | pnl | exit_reason |", "|---|---|---|---|---|"]
        for c in all_closed[:10]:
            lines.append(f"| {c.get('exit_date')} | {c['arm']} | {c.get('occ')} | "
                         f"${c.get('pnl', 0):+,.0f} | {c.get('exit_reason')} |")
    else:
        lines.append("No closed trades yet.")

    brier = _arm8_brier()
    if brier:
        lines.append(brier)
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Write experiments/SCOREBOARD.md from all ledgers")
    ap.parse_args()
    try:
        md = build_scoreboard()
        with open(SCOREBOARD_MD, "w", encoding="utf-8") as f:
            f.write(md)
        print(md)
        print(f"Written: {SCOREBOARD_MD}")
        common.log_run("scoreboard.py", sys.argv[1:], True, "written")
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("scoreboard.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
