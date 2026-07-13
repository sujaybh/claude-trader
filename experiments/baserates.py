"""Base-rate replay engine — replays a setup signature against the snapshot archive.

Spec: experiments/design/ARM9_TIME_TRAVELER.md. Underlying-price replay, not options
replay: a +1% underlying move over the horizon ~ a winning ~0.5-delta options trade,
which the +/-1% win/loss bands encode.

Usage: python experiments/baserates.py --sig "RS-|MOVE_BIG|VIX_NORM|KINK_NO" --direction put
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import json
import re

import common
import screener

WIN_BAND = 0.01   # return > +1% = win, < -1% = loss, else flat


def signature(row: dict, vixy: float) -> str:
    """row is a screener row. Returns e.g. 'RS+|MOVE_BIG|VIX_NORM|KINK_NO'"""
    rs = 'RS+' if row['rs_5d'] > 0.01 else 'RS-' if row['rs_5d'] < -0.01 else 'RS0'
    move = 'MOVE_BIG' if row['abs_move'] > 2.0 else 'MOVE_SMALL'
    vix = 'VIX_HIGH' if (vixy or 0) > 25 else 'VIX_NORM'
    kink = 'KINK_YES' if row['iv_kink'] > 0.10 else 'KINK_NO'
    return '|'.join([rs, move, vix, kink])


def _open_snapshot_files() -> list[tuple[str, str]]:
    """[(date, path)] of all *_open.json snapshots, oldest to newest."""
    if not os.path.isdir(common.SNAPSHOTS_DIR):
        return []
    pat = re.compile(r"^(\d{4}-\d{2}-\d{2})_open\.json$")
    out = []
    for fn in os.listdir(common.SNAPSHOTS_DIR):
        m = pat.match(fn)
        if m:
            out.append((m.group(1), os.path.join(common.SNAPSHOTS_DIR, fn)))
    out.sort()
    return out


def _rows_for(date: str, snap_path: str) -> list[dict]:
    """Screener rows for a historical open session — cached screen file if present."""
    screen_path = os.path.join(common.SNAPSHOTS_DIR, f"{date}_open_screen.json")
    screen = common.load_json(screen_path)
    if screen is not None:
        return screen.get("rows", [])
    return screener.compute_rows(common.load_snapshot(snap_path))


def _prices_for(snap_path: str) -> dict:
    snap = common.load_snapshot(snap_path)
    return {t: d.get("price") for t, d in snap.get("tickers", {}).items()}


def snapshot_day_count() -> int:
    return len(_open_snapshot_files())


def replay(sig: str, direction: str, horizon_days: int = 5) -> dict:
    """Scan all open snapshots oldest to newest; for each historical date where any
    ticker matched sig, simulate an underlying-price trade over horizon_days."""
    files = _open_snapshot_files()
    dates = [d for d, _ in files]
    paths = {d: p for d, p in files}

    matches = []   # (date, ticker, entry_price)
    prices_cache: dict[str, dict] = {}
    for date, path in files:
        snap = common.load_snapshot(path)
        vixy = snap.get("vixy")
        prices_cache[date] = {t: d.get("price") for t, d in snap.get("tickers", {}).items()}
        for row in _rows_for(date, path):
            if signature(row, vixy) == sig:
                entry = prices_cache[date].get(row["ticker"])
                if entry:
                    matches.append((date, row["ticker"], entry))

    n = wins = losses = flat = 0
    returns = []
    examples = []
    for date, ticker, entry in matches:
        d0 = common.parse_date(date)
        exit_date = next((d for d in dates
                          if (common.parse_date(d) - d0).days >= horizon_days), None)
        if exit_date is None:
            continue  # no resolvable exit yet
        if exit_date not in prices_cache:
            prices_cache[exit_date] = _prices_for(paths[exit_date])
        exit_price = prices_cache[exit_date].get(ticker)
        if not exit_price:
            continue
        ret = (exit_price - entry) / entry
        if direction == "put":
            ret = -ret
        n += 1
        returns.append(ret)
        if ret > WIN_BAND:
            wins += 1
        elif ret < -WIN_BAND:
            losses += 1
        else:
            flat += 1
        if len(examples) < 3:
            examples.append({"date": date, "ticker": ticker, "entry": entry,
                             "exit_date": exit_date, "exit": exit_price,
                             "return_pct": round(ret * 100, 2)})

    return {
        "sig": sig, "n": n, "wins": wins, "losses": losses, "flat": flat,
        "avg_return_pct": round(sum(returns) / n * 100, 2) if n else None,
        "examples": examples,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Replay a setup signature against the snapshot archive")
    ap.add_argument("--sig", required=True, help='e.g. "RS-|MOVE_BIG|VIX_NORM|KINK_NO"')
    ap.add_argument("--direction", choices=["call", "put"], required=True)
    ap.add_argument("--horizon", type=int, default=5, help="horizon in days (default 5)")
    args = ap.parse_args()
    try:
        result = replay(args.sig, args.direction, args.horizon)
        print(json.dumps(result, indent=2))
        print(f"(history depth: {snapshot_day_count()} open-session snapshot days)")
        common.log_run("baserates.py", sys.argv[1:], True, f"n={result['n']}")
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("baserates.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
