"""The opportunity funnel — ranks all tickers by "interestingness" from a frozen snapshot.

Spec: experiments/design/01_FOUNDATION.md section 6. No API calls; snapshot only.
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

import common
import pricing

NULL_SPREAD_Q = 999.0


def _five_day_return(tdata: dict):
    bars = tdata.get("daily_bars") or []
    if len(bars) < 2:
        return None
    first, last = bars[0]["close"], bars[-1]["close"]
    if not first:
        return None
    return (last - first) / first


def _atm_contract(chain: dict, spot: float, opt_type: str):
    if not chain or not chain.get("contracts"):
        return None
    cands = [c for c in chain["contracts"] if c["type"] == opt_type and c.get("mid")]
    if not cands:
        return None
    return min(cands, key=lambda c: abs(c["strike"] - spot))


def _sector_benchmark(ticker: str) -> str:
    """First sector ETF from universe config; SPY for ETFs (and SPY itself)."""
    from universe.config import UNIVERSE
    for s in UNIVERSE:
        if s.ticker == ticker:
            return s.sector_etfs[0] if s.sector_etfs else "SPY"
    return "SPY"


def compute_rows(snapshot: dict) -> list[dict]:
    """Feature rows for every ticker in the snapshot, sorted by score desc, ranked."""
    tickers = snapshot.get("tickers", {})
    rows = []
    for ticker, tdata in tickers.items():
        r5 = _five_day_return(tdata)
        bench = _sector_benchmark(ticker)
        bench_r5 = _five_day_return(tickers.get(bench, {})) if bench in tickers else None
        rs_5d = (r5 - bench_r5) if (r5 is not None and bench_r5 is not None) else 0.0

        abs_move = abs(tdata.get("change_pct") or 0.0)

        spot = tdata.get("price") or 0.0
        chains = tdata.get("chains") or {}
        med, lng = chains.get("medium"), chains.get("long")

        atm_med = _atm_contract(med, spot, "call") or _atm_contract(med, spot, "put")
        if atm_med and atm_med.get("mid"):
            spread_q = ((atm_med.get("ask") or 0) - (atm_med.get("bid") or 0)) / atm_med["mid"]
        else:
            spread_q = NULL_SPREAD_Q

        def _atm_iv(chain):
            c = _atm_contract(chain, spot, "call") or _atm_contract(chain, spot, "put")
            return c.get("iv") if c and (c.get("iv") or 0) > 0 else None
        iv_med, iv_long = _atm_iv(med), _atm_iv(lng)
        iv_kink = (iv_med - iv_long) if (iv_med is not None and iv_long is not None) else 0.0

        news_n = sum(1 for n in (tdata.get("news") or []) if ticker in (n.get("symbols") or []))

        em = pricing.expected_move_pct(ticker, snapshot, "medium")

        score = (2.0 * abs(rs_5d) + 1.0 * abs_move + 3.0 * max(0.0, iv_kink * 10)
                 + 0.3 * news_n - 5.0 * min(spread_q, 1.0))
        rows.append({
            "ticker": ticker,
            "rs_5d": round(rs_5d, 5),
            "abs_move": round(abs_move, 3),
            "spread_q": round(spread_q, 4),
            "iv_kink": round(iv_kink, 4),
            "news_n": news_n,
            "expected_move": em,
            "score": round(score, 4),
        })
    rows.sort(key=lambda r: r["score"], reverse=True)
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


def screen_path_for(snapshot_path: str) -> str:
    base = os.path.basename(snapshot_path).replace(".json", "_screen.json")
    return os.path.join(os.path.dirname(snapshot_path), base)


def run_screen(snapshot_path: str, top: int = 5) -> dict:
    snapshot = common.load_snapshot(snapshot_path)
    rows = compute_rows(snapshot)
    out = {"date": snapshot["date"], "session": snapshot["session"], "rows": rows}
    out_path = screen_path_for(snapshot_path)
    common.save_json(out_path, out)

    print(f"Screen for {snapshot['date']} {snapshot['session']} "
          f"({len(rows)} tickers) -> {out_path}")
    hdr = f"{'rank':>4} {'ticker':<7}{'score':>8} {'rs_5d':>8} {'abs_mv':>7} " \
          f"{'sprd_q':>8} {'iv_kink':>8} {'news':>5} {'exp_mv':>7}"
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        em = f"{r['expected_move']*100:.1f}%" if r["expected_move"] is not None else "n/a"
        marker = " <-- top" if r["rank"] <= top else ""
        print(f"{r['rank']:>4} {r['ticker']:<7}{r['score']:>8.2f} {r['rs_5d']*100:>7.2f}% "
              f"{r['abs_move']:>6.2f}% {min(r['spread_q'],9.99):>8.3f} {r['iv_kink']:>8.3f} "
              f"{r['news_n']:>5} {em:>7}{marker}")
    return out


def load_screen(snapshot_path: str, top: int = 5) -> dict:
    """Load the screen for a snapshot, computing it first if missing."""
    path = screen_path_for(snapshot_path)
    screen = common.load_json(path)
    if screen is None:
        screen = run_screen(snapshot_path, top)
    return screen


def main() -> int:
    ap = argparse.ArgumentParser(description="Rank snapshot tickers by interestingness")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    ap.add_argument("--top", type=int, default=5, help="highlight top N (default 5)")
    args = ap.parse_args()

    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found. Run freeze_snapshot.py first.")
        common.log_run("screener.py", sys.argv[1:], True, "no snapshot - nothing to do")
        return 0
    try:
        run_screen(snapshot_path, args.top)
        common.log_run("screener.py", sys.argv[1:], True, os.path.basename(snapshot_path))
        return 0
    except Exception as e:
        common.log_run("screener.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        raise


if __name__ == "__main__":
    sys.exit(main())
