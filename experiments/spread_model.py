"""Synthetic bid/ask spread model — the backtest's one honest fake.

Historical option quotes don't exist on our data plan (03_BACKTEST.md section 1), so
rebuilt snapshots carry synthetic spreads fitted from REAL frozen snapshots (every
live League day contributes two). Calibrated to err WIDE (percentile > 50) so the sim
never flatters fills.

Fit:   python experiments/spread_model.py fit [--snapshots-dir D] [--pctile 0.65] [--out F]
Apply: spread_model.apply(model, ticker, spot, strike, dte, mid) -> (bid, ask)
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import math
import re

import common

DEFAULT_MODEL_PATH = os.path.join(_HERE, "sim", "spread_model.json")
DEFAULT_PCTILE = 0.65
MIN_CELL_OBS = 5          # cells thinner than this fall back to the ticker level
FALLBACK_SPREAD = 0.10    # global cold-start: 10% of mid, just under the 12% gate

# Bucket edges
_MNY_EDGES = (0.005, 0.015, 0.03)          # |strike/spot - 1|: m0..m3
_DTE_EDGES = (3, 14, 45)                   # d0: <=3, d1: 4-14, d2: 15-45, d3: 46+


def _mny_bucket(spot: float, strike: float) -> str:
    m = abs(strike / spot - 1.0) if spot else 99
    for i, e in enumerate(_MNY_EDGES):
        if m <= e:
            return f"m{i}"
    return f"m{len(_MNY_EDGES)}"


def _dte_bucket(dte: int) -> str:
    for i, e in enumerate(_DTE_EDGES):
        if dte <= e:
            return f"d{i}"
    return f"d{len(_DTE_EDGES)}"


def _pctile(values: list[float], q: float) -> float:
    vs = sorted(values)
    if not vs:
        return FALLBACK_SPREAD
    idx = q * (len(vs) - 1)
    lo, hi = int(math.floor(idx)), int(math.ceil(idx))
    if lo == hi:
        return vs[lo]
    frac = idx - lo
    return vs[lo] * (1 - frac) + vs[hi] * frac


def fit(snapshots_dir: str, pctile: float = DEFAULT_PCTILE) -> dict:
    """Scan every *_open/close.json real snapshot and fit spread% per
    (ticker|mny|dte) cell with hierarchical ticker/global fallbacks."""
    pat = re.compile(r"^\d{4}-\d{2}-\d{2}_(open|close)\.json$")
    files = sorted(f for f in os.listdir(snapshots_dir) if pat.match(f))
    cells: dict[str, list[float]] = {}
    per_ticker: dict[str, list[float]] = {}
    all_obs: list[float] = []
    n_contracts = 0

    for fn in files:
        snap = common.load_json(os.path.join(snapshots_dir, fn))
        if not snap or snap.get("meta", {}).get("synthetic_quotes"):
            continue  # never fit on our own fakes
        for ticker, tdata in (snap.get("tickers") or {}).items():
            spot = tdata.get("price") or 0
            for _cname, chain in (tdata.get("chains") or {}).items():
                dte = chain.get("dte") or 0
                for c in chain.get("contracts") or []:
                    bid, ask, mid = c.get("bid") or 0, c.get("ask") or 0, c.get("mid")
                    if not mid or mid <= 0 or bid <= 0 or ask <= bid:
                        continue
                    s = (ask - bid) / mid
                    if s <= 0 or s > 3.0:
                        continue
                    key = f"{ticker}|{_mny_bucket(spot, c['strike'])}|{_dte_bucket(dte)}"
                    cells.setdefault(key, []).append(s)
                    per_ticker.setdefault(ticker, []).append(s)
                    all_obs.append(s)
                    n_contracts += 1

    model = {
        "meta": {"pctile": pctile, "files": files, "n_obs": n_contracts,
                 "min_cell_obs": MIN_CELL_OBS},
        "cells": {k: round(_pctile(v, pctile), 4)
                  for k, v in cells.items() if len(v) >= MIN_CELL_OBS},
        "ticker": {t: round(_pctile(v, pctile), 4) for t, v in per_ticker.items()},
        "global": round(_pctile(all_obs, pctile), 4) if all_obs else FALLBACK_SPREAD,
    }
    return model


def load_model(path: str = DEFAULT_MODEL_PATH) -> dict:
    m = common.load_json(path)
    if m is None:
        return {"meta": {"pctile": None, "cold_start": True}, "cells": {},
                "ticker": {}, "global": FALLBACK_SPREAD}
    return m


def spread_pct(model: dict, ticker: str, spot: float, strike: float, dte: int) -> float:
    key = f"{ticker}|{_mny_bucket(spot, strike)}|{_dte_bucket(dte)}"
    if key in model.get("cells", {}):
        return model["cells"][key]
    if ticker in model.get("ticker", {}):
        return model["ticker"][ticker]
    return model.get("global", FALLBACK_SPREAD)


def apply(model: dict, ticker: str, spot: float, strike: float, dte: int, mid: float):
    """Synthesize (bid, ask) around a mid. Symmetric half-spread, bid floored at 0."""
    s = spread_pct(model, ticker, spot, strike, dte)
    half = mid * s / 2.0
    return round(max(mid - half, 0.0), 4), round(mid + half, 4)


def main() -> int:
    ap = argparse.ArgumentParser(description="Fit the synthetic spread model from real snapshots")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fit", help="fit from real frozen snapshots")
    f.add_argument("--snapshots-dir", default=os.path.join(_HERE, "snapshots"),
                   help="dir of REAL snapshots (default: live experiments/snapshots)")
    f.add_argument("--pctile", type=float, default=DEFAULT_PCTILE)
    f.add_argument("--out", default=DEFAULT_MODEL_PATH)
    args = ap.parse_args()

    model = fit(args.snapshots_dir, args.pctile)
    common.save_json(args.out, model)
    print(f"spread model: {model['meta']['n_obs']} observations from "
          f"{len(model['meta']['files'])} snapshot(s) -> {len(model['cells'])} cells, "
          f"{len(model['ticker'])} tickers, global={model['global']:.4f}")
    print(f"written: {args.out}")
    common.log_run("spread_model.py", sys.argv[1:], True,
                   f"n_obs={model['meta']['n_obs']} global={model['global']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
