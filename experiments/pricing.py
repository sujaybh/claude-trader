"""Black-Scholes marking and settlement for the league's virtual books.

Spec: experiments/design/01_FOUNDATION.md section 2.
Hand-rolled BS via math.erf — no scipy.
"""
from __future__ import annotations

import math
import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import common
from common import parse_occ_full, parse_date

DEFAULT_IV = 0.30


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(option_type: str, S: float, K: float, T_years: float,
             iv: float, r: float = 0.04) -> float:
    """European BS price. option_type is 'call' or 'put'. Returns intrinsic if T<=0 or iv<=0."""
    if T_years <= 0 or iv <= 0:
        return max(0.0, S - K) if option_type == 'call' else max(0.0, K - S)
    d1 = (math.log(S / K) + (r + 0.5 * iv * iv) * T_years) / (iv * math.sqrt(T_years))
    d2 = d1 - iv * math.sqrt(T_years)
    if option_type == 'call':
        return S * norm_cdf(d1) - K * math.exp(-r * T_years) * norm_cdf(d2)
    return K * math.exp(-r * T_years) * norm_cdf(-d2) - S * norm_cdf(-d1)


def _iter_chains(tdata: dict):
    for name, chain in (tdata.get("chains") or {}).items():
        if chain and chain.get("contracts"):
            yield name, chain


def mark_contract(occ: str, snapshot: dict):
    """Market mark beats model mark: if the OCC appears in any snapshot chain with a
    non-null mid, return that mid. Otherwise Black-Scholes it. Returns None if the
    underlying is missing from the snapshot or the OCC does not parse."""
    for tdata in snapshot.get("tickers", {}).values():
        for _name, chain in _iter_chains(tdata):
            for c in chain["contracts"]:
                if c.get("occ") == occ and c.get("mid") is not None:
                    return float(c["mid"])

    parsed = parse_occ_full(occ)
    if parsed is None:
        return None
    ticker, opt_type, expiry, strike = parsed
    tdata = snapshot.get("tickers", {}).get(ticker)
    if not tdata or tdata.get("price") in (None, 0):
        return None
    S = float(tdata["price"])

    expiry_d = parse_date(expiry)
    snap_d = parse_date(snapshot["date"])

    # IV estimate: nearest-strike same-type contract in the chain closest by expiry
    iv = None
    best = None
    for _name, chain in _iter_chains(tdata):
        try:
            gap = abs((parse_date(chain["expiration"]) - expiry_d).days)
        except (KeyError, ValueError):
            continue
        if best is None or gap < best[0]:
            best = (gap, chain)
    if best is not None:
        same_type = [c for c in best[1]["contracts"]
                     if c.get("type") == opt_type and (c.get("iv") or 0) > 0]
        if same_type:
            iv = min(same_type, key=lambda c: abs(c["strike"] - strike))["iv"]
    if not iv:
        iv = DEFAULT_IV

    T = (expiry_d - snap_d).days / 365.0
    return round(bs_price(opt_type, S, strike, T, float(iv)), 4)


def settle_expired(occ: str, snapshot: dict) -> float:
    """Intrinsic value at expiry using current spot."""
    parsed = parse_occ_full(occ)
    if parsed is None:
        return 0.0
    ticker, opt_type, _expiry, strike = parsed
    tdata = snapshot.get("tickers", {}).get(ticker)
    if not tdata or tdata.get("price") in (None, 0):
        return 0.0
    S = float(tdata["price"])
    return round(max(0.0, S - strike) if opt_type == "call" else max(0.0, strike - S), 4)


def expected_move_pct(ticker: str, snapshot: dict, chain: str = "medium"):
    """ATM straddle price / spot, as a fraction (0.024 = +/-2.4%). None if unavailable."""
    tdata = snapshot.get("tickers", {}).get(ticker)
    if not tdata or tdata.get("price") in (None, 0):
        return None
    ch = (tdata.get("chains") or {}).get(chain)
    if not ch or not ch.get("contracts"):
        return None
    S = float(tdata["price"])

    strikes = sorted({c["strike"] for c in ch["contracts"]}, key=lambda k: abs(k - S))
    for K in strikes:
        call_mid = next((c["mid"] for c in ch["contracts"]
                         if c["strike"] == K and c["type"] == "call" and c.get("mid") is not None), None)
        put_mid = next((c["mid"] for c in ch["contracts"]
                        if c["strike"] == K and c["type"] == "put" and c.get("mid") is not None), None)
        if call_mid is not None and put_mid is not None:
            return round((call_mid + put_mid) / S, 5)
    return None


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="League Black-Scholes pricing (selftest)")
    ap.add_argument("--selftest", action="store_true", help="run acceptance test")
    args = ap.parse_args()
    # Spec's acceptance value 4.61 corresponds to r=0.05; the spec's code fixes r=0.04
    # (which gives 4.485). Verify the formula at r=0.05 and report the default too.
    p05 = bs_price("call", 100, 100, 0.25, 0.20, r=0.05)
    p04 = bs_price("call", 100, 100, 0.25, 0.20)
    ok = abs(p05 - 4.61) < 0.05
    print(f"bs_price('call',100,100,0.25,0.20,r=0.05) = {p05:.4f} (expect ~4.61) -> "
          f"{'PASS' if ok else 'FAIL'}   [default r=0.04 -> {p04:.4f}]")
    common.log_run("pricing.py", sys.argv[1:], ok, f"selftest bs r05={p05:.4f} r04={p04:.4f}")
    sys.exit(0 if ok else 1)
