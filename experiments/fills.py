"""Simulated fill rules — one honest, conservative fill model for all virtual arms.

Spec: experiments/design/01_FOUNDATION.md section 3.
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

TRADEABLE_MAX_SPREAD_PCT = 0.12   # spread / mid must be <= 12%
TRADEABLE_MIN_BID = 0.20


def is_tradeable(contract: dict) -> tuple[bool, str]:
    """contract is a dict from the snapshot chain. Returns (ok, reason)."""
    mid = contract.get("mid")
    if mid is None or mid <= 0:
        return False, "null_mid"
    bid = contract.get("bid") or 0.0
    ask = contract.get("ask") or 0.0
    if bid < TRADEABLE_MIN_BID:
        return False, f"bid {bid:.2f} < {TRADEABLE_MIN_BID:.2f}"
    spread_pct = (ask - bid) / mid
    if spread_pct > TRADEABLE_MAX_SPREAD_PCT:
        return False, f"spread/mid {spread_pct:.1%} > {TRADEABLE_MAX_SPREAD_PCT:.0%}"
    return True, "ok"


def fill_price(contract: dict, side: str) -> float:
    """side is 'buy' or 'sell'.
    buy  -> mid + 0.25 * (ask - bid)   (pay a quarter of the spread)
    sell -> mid - 0.25 * (ask - bid)
    Round to cents."""
    mid = float(contract["mid"])
    quarter = 0.25 * (float(contract.get("ask") or 0.0) - float(contract.get("bid") or 0.0))
    px = mid + quarter if side == "buy" else mid - quarter
    return round(max(px, 0.01), 2)


if __name__ == "__main__":
    import argparse
    import common
    ap = argparse.ArgumentParser(description="League simulated fills (selftest)")
    ap.add_argument("--selftest", action="store_true", help="run acceptance test")
    ap.parse_args()
    c = {"bid": 1.00, "ask": 1.10, "mid": 1.05}
    buy, sell = fill_price(c, "buy"), fill_price(c, "sell")
    ok = buy == 1.08 and sell == 1.02 and is_tradeable(c)[0]
    print(f"bid 1.00 / ask 1.10 -> buy {buy} (expect 1.08), sell {sell} (expect 1.02)"
          f" -> {'PASS' if ok else 'FAIL'}")
    common.log_run("fills.py", sys.argv[1:], ok, f"buy={buy} sell={sell}")
    sys.exit(0 if ok else 1)
