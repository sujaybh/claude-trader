"""Arm 1 — Coin-Flip Harness. Random direction, strict discipline, zero judgment.

Spec: experiments/design/ARM1_COINFLIP.md. Every choice here is deterministic —
adding any intelligence destroys the arm's scientific value.

Usage: python experiments/arm1_coinflip.py --snapshot <path>   (open sessions only)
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

ARM = "arm1"
DELTA_BAND = {"call": (0.40, 0.60), "put": (-0.60, -0.40)}


def coin_flip(date: str, ticker: str) -> str:
    h = hashlib.sha256(f"{date}:{ticker}".encode()).hexdigest()
    return "call" if int(h, 16) % 2 == 0 else "put"


def select_contract(chain: dict, direction: str):
    """Smallest-spread contract of `direction` with delta in the band. None if none."""
    lo, hi = DELTA_BAND[direction]
    cands = [c for c in (chain or {}).get("contracts", [])
             if c["type"] == direction and c.get("delta") is not None
             and lo <= c["delta"] <= hi and c.get("mid")]
    if not cands:
        return None
    return min(cands, key=lambda c: (c.get("ask") or 0) - (c.get("bid") or 0))


def run(snapshot_path: str) -> None:
    snapshot = common.load_snapshot(snapshot_path)
    date, session = snapshot["date"], snapshot["session"]

    if session != "open":
        print("arm1 only opens positions at open sessions - nothing to do")
        return

    if common.has_decision(ARM, date, session):
        print(f"arm1: decisions for {date} {session} already exist - nothing to do")
        return

    screen = screener.load_screen(snapshot_path)
    led = ledger_mod.load(ARM)

    if len(led["positions"]) >= common.MAX_OPEN_POSITIONS:
        common.write_decision(ARM, date, session, "NONE", "none", "pass",
                              rationale="at position cap")
        print("arm1: at position cap - pass")
        return

    placed = False
    for row in screen["rows"][:4]:
        ticker, rank = row["ticker"], row["rank"]
        direction = coin_flip(date, ticker)
        chain = (snapshot["tickers"].get(ticker, {}).get("chains") or {}).get("medium")
        contract = select_contract(chain, direction)
        if contract is None:
            print(f"arm1: {ticker} no {direction} in delta band - next candidate")
            continue

        ok, reason = fills.is_tradeable(contract)
        if not ok:
            common.write_decision(ARM, date, session, ticker, "none", "rejected",
                                  direction=direction, occ=contract["occ"],
                                  rationale=f"untradeable: {reason}",
                                  meta={"hash_direction": direction, "screener_rank": rank})
            print(f"arm1: {ticker} {contract['occ']} rejected ({reason})")
            continue

        qty = common.standard_qty(contract["mid"])
        if qty < 1:
            common.write_decision(ARM, date, session, ticker, "none", "rejected",
                                  direction=direction, occ=contract["occ"],
                                  rationale="1 contract exceeds cost cap",
                                  meta={"hash_direction": direction, "screener_rank": rank})
            continue

        fill = fills.fill_price(contract, "buy")
        pos = ledger_mod.open_position(led, contract, qty, fill, date,
                                       f"{date}_{session}_{ticker}.json")
        if pos is None:
            continue

        common.write_decision(
            ARM, date, session, ticker, "none",
            "buy_call" if direction == "call" else "buy_put",
            direction=direction, occ=contract["occ"], qty=qty,
            rationale="coin flip (deterministic hash) + smallest-spread 0.5-delta contract",
            meta={"hash_direction": direction, "screener_rank": rank,
                  "fill": fill, "position_id": pos["id"]})
        ledger_mod.save(ARM, led)
        print(f"arm1: OPENED {contract['occ']} x{qty} @ {fill} "
              f"({direction}, rank {rank}) cost ${fill*100*qty:,.0f}")
        placed = True
        break

    if not placed:
        common.write_decision(ARM, date, session, "NONE", "none", "pass",
                              rationale="no tradeable candidate in screener top 4")
        print("arm1: no tradeable candidate - pass")
    ledger_mod.save(ARM, led)


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 1 coin-flip session (open only)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found - nothing to do.")
        common.log_run("arm1_coinflip.py", sys.argv[1:], True, "no snapshot")
        return 0
    try:
        run(snapshot_path)
        common.log_run("arm1_coinflip.py", sys.argv[1:], True, os.path.basename(snapshot_path))
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm1_coinflip.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
