"""V1 validation gate — can we discover EXPIRED option contracts for a past date?

Two candidate paths (04_BACKTEST_TESTS.md V1):
  A. Trading API GET /v2/options/contracts with status active+inactive
  B. Strike-grid synthesis + historical option-bars probe (symbols with bars existed)

Usage: python experiments/v1_contracts_spike.py --date 2026-04-15 --tickers SPY,NVDA
Writes experiments/sim/validation/V1_<date>.json and prints PASS/FAIL per path.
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
from datetime import datetime, timedelta

import common
import bt_common

CHAIN_RANGES = {"medium": (4, 14), "long": (15, 45)}
PASS_FRACTION = 0.80


def _clients():
    from config import Config
    from alpaca.trading.client import TradingClient
    from alpaca.data.historical import StockHistoricalDataClient, OptionHistoricalDataClient
    cfg = Config.from_env()
    return (
        TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=True),
        StockHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_secret_key),
        OptionHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_secret_key),
    )


def _spot_on(stock_client, ticker: str, day) -> float:
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    req = StockBarsRequest(symbol_or_symbols=ticker, timeframe=TimeFrame.Day,
                           start=(day - timedelta(days=7)).isoformat(),
                           end=(day + timedelta(days=1)).isoformat())
    bars = sorted(stock_client.get_stock_bars(req).data.get(ticker, []),
                  key=lambda b: b.timestamp)
    if not bars:
        raise RuntimeError(f"no daily bars for {ticker} around {day}")
    return float(bars[-1].close)


def path_a_contracts(trading_client, ticker: str, expiry, lo: float, hi: float) -> set[float]:
    """Strikes returned by the contracts endpoint (active + inactive)."""
    from alpaca.trading.requests import GetOptionContractsRequest
    from alpaca.trading.enums import AssetStatus
    strikes: set[float] = set()
    for status in (AssetStatus.ACTIVE, AssetStatus.INACTIVE):
        page = None
        while True:
            req = GetOptionContractsRequest(
                underlying_symbols=[ticker], status=status,
                expiration_date=expiry,
                strike_price_gte=str(lo), strike_price_lte=str(hi),
                limit=1000, page_token=page)
            try:
                resp = trading_client.get_option_contracts(req)
            except Exception as e:
                print(f"    contracts endpoint ({status}): {type(e).__name__}: {e}")
                break
            for c in (resp.option_contracts or []):
                strikes.add(float(c.strike_price))
            page = resp.next_page_token
            if not page:
                break
    return strikes


def path_b_probe(option_client, ticker: str, expiry, spot: float, radius_pct: float,
                 day) -> set[float]:
    """Strikes whose synthesized OCC symbols have historical bars on/near the date."""
    from alpaca.data.requests import OptionBarsRequest
    from alpaca.data.timeframe import TimeFrame
    candidates = []
    for k in bt_common.strike_grid(spot, radius_pct):
        for t in ("call", "put"):
            candidates.append(bt_common.occ_symbol(ticker, expiry, t, k))
    found: set[float] = set()
    for i in range(0, len(candidates), 100):
        chunk = candidates[i:i + 100]
        req = OptionBarsRequest(symbol_or_symbols=chunk, timeframe=TimeFrame.Day,
                                start=(day - timedelta(days=5)).isoformat(),
                                end=(day + timedelta(days=1)).isoformat())
        try:
            data = option_client.get_option_bars(req).data
        except Exception as e:
            print(f"    bars probe chunk {i//100}: {type(e).__name__}: {e}")
            continue
        for occ, bars in (data or {}).items():
            if bars:
                parsed = common.parse_occ_full(occ)
                if parsed:
                    found.add(parsed[3])
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description="V1: expired-contract discovery spike")
    ap.add_argument("--date", required=True, help="past sim date YYYY-MM-DD")
    ap.add_argument("--tickers", default="SPY,NVDA")
    args = ap.parse_args()

    day = common.parse_date(args.date)
    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]

    from universe.config import UNIVERSE
    uni = {s.ticker: s for s in UNIVERSE}

    trading, stock, option = _clients()
    results = {"date": args.date, "tickers": {}, "pass": True}

    for ticker in tickers:
        sym = uni.get(ticker)
        if sym is None:
            print(f"{ticker}: not in universe, skipped")
            continue
        spot = _spot_on(stock, ticker, day)
        print(f"\n{ticker} spot on {args.date}: {spot:.2f}")
        results["tickers"][ticker] = {"spot": spot, "chains": {}}

        for cname, (dmin, dmax) in CHAIN_RANGES.items():
            expiry = bt_common.expiry_for_date(sym.expiry_schedule, dmin, dmax, day)
            lo = spot * (1 - sym.strike_radius_pct)
            hi = spot * (1 + sym.strike_radius_pct)
            print(f"  {cname}: expiry {expiry} radius [{lo:.2f}, {hi:.2f}]")

            a = path_a_contracts(trading, ticker, expiry, lo, hi)
            b = path_b_probe(option, ticker, expiry, spot, sym.strike_radius_pct, day)
            union = a | b
            frac_a = len(a) / len(union) if union else 0.0
            frac_b = len(b) / len(union) if union else 0.0
            winner = ("A" if frac_a >= PASS_FRACTION else
                      "B" if frac_b >= PASS_FRACTION else None)
            # Small unions are legitimate (e.g. NVDA's $2.50 grid fits 4 strikes in a
            # 3% radius) — what matters is that a winning path exists and, when both
            # paths return data, that they corroborate each other.
            agree = (len(a & b) / len(union)) if union else 0.0
            ok = winner is not None and len(union) >= 2 and \
                (agree >= 0.5 or not a or not b)
            results["pass"] = results["pass"] and ok
            results["tickers"][ticker]["chains"][cname] = {
                "expiry": str(expiry), "strikes_a": sorted(a), "strikes_b": sorted(b),
                "frac_a": round(frac_a, 3), "frac_b": round(frac_b, 3),
                "agreement": round(agree, 3), "winner": winner, "ok": ok,
            }
            print(f"    path A (contracts endpoint): {len(a)} strikes ({frac_a:.0%} of union)")
            print(f"    path B (grid + bars probe):  {len(b)} strikes ({frac_b:.0%} of union)")
            print(f"    cross-path agreement: {agree:.0%}")
            if union and len(union) < 5:
                print(f"    note: thin chain ({len(union)} strikes) — real grid step is coarse here")
            print(f"    -> {'PASS via ' + winner if ok else 'FAIL'}")

    out = os.path.join(_HERE, "sim", "validation", f"V1_{args.date}.json")
    common.save_json(out, results)
    print(f"\nV1 overall: {'PASS' if results['pass'] else 'FAIL'}  ({out})")
    common.log_run("v1_contracts_spike.py", sys.argv[1:], results["pass"], args.date)
    return 0 if results["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
