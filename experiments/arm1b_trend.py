"""Arm 1b — Trend Harness. Same strict discipline as Arm 1 (Coin-Flip), but the
direction is the sign of the ticker's 5-day move instead of a random hash.

Motivation (POSTMORTEMS run2 review): Arm 1's only regime weakness is clean rallies —
random puts bleed when the tape only rises. Tilting direction with the 5-day trend
should patch that RALLY hole while keeping the harness (screener funnel, delta band,
smallest-spread pick, +40/-30 exits) byte-identical to Arm 1, so a 1-vs-1b comparison
isolates *exactly* the value of the trend tilt and nothing else.

Everything except `direction()` is copied from arm1_coinflip.py deliberately.

Usage: python experiments/arm1b_trend.py --snapshot <path>   (open sessions only)
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import hashlib

import common
import fills
import ledger as ledger_mod
import screener

ARM = "arm1b"
DELTA_BAND = {"call": (0.40, 0.60), "put": (-0.60, -0.40)}


def _five_day_return(tdata: dict):
    bars = (tdata or {}).get("daily_bars") or []
    if len(bars) < 2 or not bars[0].get("close"):
        return None
    return (bars[-1]["close"] - bars[0]["close"]) / bars[0]["close"]


def direction(date: str, ticker: str, tdata: dict) -> str:
    """Trend: call if the 5-day move is >= 0, put if < 0. When history is missing
    (r5 is None) fall back to Arm 1's deterministic hash so the arm always acts and
    stays reproducible — never introduce judgment or randomness."""
    r5 = _five_day_return(tdata)
    if r5 is None:
        h = hashlib.sha256(f"{date}:{ticker}".encode()).hexdigest()
        return "call" if int(h, 16) % 2 == 0 else "put"
    return "call" if r5 >= 0 else "put"


def select_contract(chain: dict, direction_: str):
    """Smallest-spread contract of `direction_` with delta in the band. None if none."""
    lo, hi = DELTA_BAND[direction_]
    cands = [c for c in (chain or {}).get("contracts", [])
             if c["type"] == direction_ and c.get("delta") is not None
             and lo <= c["delta"] <= hi and c.get("mid")]
    if not cands:
        return None
    return min(cands, key=lambda c: (c.get("ask") or 0) - (c.get("bid") or 0))


def run(snapshot_path: str) -> None:
    snapshot = common.load_snapshot(snapshot_path)
    date, session = snapshot["date"], snapshot["session"]

    if session != "open":
        print("arm1b only opens positions at open sessions - nothing to do")
        return

    if common.has_decision(ARM, date, session):
        print(f"arm1b: decisions for {date} {session} already exist - nothing to do")
        return

    screen = screener.load_screen(snapshot_path)
    led = ledger_mod.load(ARM)

    if len(led["positions"]) >= common.MAX_OPEN_POSITIONS:
        common.write_decision(ARM, date, session, "NONE", "none", "pass",
                              rationale="at position cap")
        print("arm1b: at position cap - pass")
        return

    placed = False
    for row in screen["rows"][:4]:
        ticker, rank = row["ticker"], row["rank"]
        tdata = snapshot["tickers"].get(ticker, {})
        dir_ = direction(date, ticker, tdata)
        chain = (tdata.get("chains") or {}).get("medium")
        contract = select_contract(chain, dir_)
        if contract is None:
            print(f"arm1b: {ticker} no {dir_} in delta band - next candidate")
            continue

        ok, reason = fills.is_tradeable(contract)
        if not ok:
            common.write_decision(ARM, date, session, ticker, "none", "rejected",
                                  direction=dir_, occ=contract["occ"],
                                  rationale=f"untradeable: {reason}",
                                  meta={"trend_direction": dir_, "screener_rank": rank,
                                        "r5": _five_day_return(tdata)})
            print(f"arm1b: {ticker} {contract['occ']} rejected ({reason})")
            continue

        qty = common.standard_qty(contract["mid"])
        if qty < 1:
            common.write_decision(ARM, date, session, ticker, "none", "rejected",
                                  direction=dir_, occ=contract["occ"],
                                  rationale="1 contract exceeds cost cap",
                                  meta={"trend_direction": dir_, "screener_rank": rank})
            continue

        fill = fills.fill_price(contract, "buy")
        pos = ledger_mod.open_position(led, contract, qty, fill, date,
                                       f"{date}_{session}_{ticker}.json")
        if pos is None:
            continue

        common.write_decision(
            ARM, date, session, ticker, "none",
            "buy_call" if dir_ == "call" else "buy_put",
            direction=dir_, occ=contract["occ"], qty=qty,
            rationale="5-day trend direction + smallest-spread 0.5-delta contract",
            meta={"trend_direction": dir_, "screener_rank": rank,
                  "r5": _five_day_return(tdata), "fill": fill, "position_id": pos["id"]})
        ledger_mod.save(ARM, led)
        print(f"arm1b: OPENED {contract['occ']} x{qty} @ {fill} "
              f"({dir_}, rank {rank}, r5={_five_day_return(tdata)}) cost ${fill*100*qty:,.0f}")
        placed = True
        break

    if not placed:
        common.write_decision(ARM, date, session, "NONE", "none", "pass",
                              rationale="no tradeable candidate in screener top 4")
        print("arm1b: no tradeable candidate - pass")
    ledger_mod.save(ARM, led)


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 1b trend session (open only)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found - nothing to do.")
        common.log_run("arm1b_trend.py", sys.argv[1:], True, "no snapshot")
        return 0
    try:
        run(snapshot_path)
        common.log_run("arm1b_trend.py", sys.argv[1:], True, os.path.basename(snapshot_path))
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm1b_trend.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
