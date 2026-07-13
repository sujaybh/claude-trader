"""V2 golden snapshot diff — rebuilt snapshot vs. the real frozen one, field by field.

If this fails, sim scores are fiction (03_BACKTEST.md section 9 V2). Thresholds live
here, encoded once; 04_BACKTEST_TESTS.md documents them.

Usage: python experiments/golden_diff.py --real <real.json> --rebuilt <rebuilt.json>
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import statistics

import common
import fills

THRESHOLDS = {
    "price_abs": 0.05,            # $ per underlying
    "daily_close_abs": 0.05,      # $ per bar
    "membership_overlap": 0.90,   # fraction, per ticker-chain
    "mid_err_median_vs_half_spread": 1.0,   # median |mid err| <= 1.0 * half real spread
    "mid_err_p90_vs_spread": 1.0,           # p90 |mid err| <= 1.0 * full real spread
    "iv_err_median": 0.03,
    "spread_ratio_max": 2.0,      # synthetic median spread% <= 2x real p75
    "tradeability_agreement": 0.85,
}


def _pctl(vals, q):
    if not vals:
        return None
    vs = sorted(vals)
    return vs[min(int(q * len(vs)), len(vs) - 1)]


def _contracts_by_occ(chain):
    return {c["occ"]: c for c in (chain or {}).get("contracts", []) if c.get("occ")}


def compare(real: dict, rebuilt: dict) -> dict:
    report = {"checks": [], "pass": True}

    def check(name, ok, detail):
        report["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            report["pass"] = False

    # Underlying prices + daily bars
    for ticker, rt in (real.get("tickers") or {}).items():
        bt = (rebuilt.get("tickers") or {}).get(ticker)
        if bt is None:
            check(f"{ticker}.present", False, "missing from rebuilt")
            continue
        if rt.get("price") and bt.get("price"):
            d = abs(rt["price"] - bt["price"])
            check(f"{ticker}.price", d <= THRESHOLDS["price_abs"],
                  f"real {rt['price']} rebuilt {bt['price']} diff {d:.4f}")
        r_closes = {b["date"]: b["close"] for b in rt.get("daily_bars") or []}
        b_closes = {b["date"]: b["close"] for b in bt.get("daily_bars") or []}
        common_dates = sorted(set(r_closes) & set(b_closes))
        if common_dates:
            worst = max(abs(r_closes[d] - b_closes[d]) for d in common_dates)
            check(f"{ticker}.daily_closes", worst <= THRESHOLDS["daily_close_abs"],
                  f"{len(common_dates)} shared bars, worst diff {worst:.4f}")

        # Chains
        for cname, rchain in (rt.get("chains") or {}).items():
            bchain = (bt.get("chains") or {}).get(cname)
            r_by = {o: c for o, c in _contracts_by_occ(rchain).items()
                    if c.get("mid") is not None}
            b_by = {o: c for o, c in _contracts_by_occ(bchain).items()
                    if c.get("mid") is not None}
            if not r_by:
                continue
            shared = set(r_by) & set(b_by)
            overlap = len(shared) / len(r_by)
            check(f"{ticker}.{cname}.membership",
                  overlap >= THRESHOLDS["membership_overlap"],
                  f"{len(shared)}/{len(r_by)} real contracts matched ({overlap:.0%})")
            if not shared:
                continue

            mid_errs, iv_errs, half_spreads, spreads_real, spreads_syn = [], [], [], [], []
            trade_agree = 0
            for occ in shared:
                rc, bc = r_by[occ], b_by[occ]
                mid_errs.append(abs(rc["mid"] - bc["mid"]))
                half_spreads.append(max(((rc.get("ask") or 0) - (rc.get("bid") or 0)) / 2, 0.01))
                if (rc.get("iv") or 0) > 0 and (bc.get("iv") or 0) > 0:
                    iv_errs.append(abs(rc["iv"] - bc["iv"]))
                if rc.get("mid"):
                    spreads_real.append(((rc.get("ask") or 0) - (rc.get("bid") or 0)) / rc["mid"])
                if bc.get("mid"):
                    spreads_syn.append(((bc.get("ask") or 0) - (bc.get("bid") or 0)) / bc["mid"])
                if fills.is_tradeable(rc)[0] == fills.is_tradeable(bc)[0]:
                    trade_agree += 1

            med_err = statistics.median(mid_errs)
            med_half = statistics.median(half_spreads)
            check(f"{ticker}.{cname}.mid_median",
                  med_err <= THRESHOLDS["mid_err_median_vs_half_spread"] * med_half,
                  f"median |mid err| {med_err:.4f} vs half-spread {med_half:.4f}")
            p90_err, p90_spread = _pctl(mid_errs, 0.9), 2 * med_half
            check(f"{ticker}.{cname}.mid_p90",
                  p90_err <= THRESHOLDS["mid_err_p90_vs_spread"] * p90_spread,
                  f"p90 |mid err| {p90_err:.4f} vs spread {p90_spread:.4f}")
            if iv_errs:
                check(f"{ticker}.{cname}.iv",
                      statistics.median(iv_errs) <= THRESHOLDS["iv_err_median"],
                      f"median |iv err| {statistics.median(iv_errs):.4f}")
            if spreads_real and spreads_syn:
                syn_med = statistics.median(spreads_syn)
                real_med = statistics.median(spreads_real)
                real_p75 = _pctl(spreads_real, 0.75)
                ok = syn_med >= real_med * 0.9 and syn_med <= THRESHOLDS["spread_ratio_max"] * real_p75
                check(f"{ticker}.{cname}.spread_dist", ok,
                      f"syn median {syn_med:.3f} vs real median {real_med:.3f} / p75 {real_p75:.3f}")
            check(f"{ticker}.{cname}.tradeability",
                  trade_agree / len(shared) >= THRESHOLDS["tradeability_agreement"],
                  f"{trade_agree}/{len(shared)} agree ({trade_agree/len(shared):.0%})")

    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="V2 golden snapshot diff")
    ap.add_argument("--real", required=True)
    ap.add_argument("--rebuilt", required=True)
    ap.add_argument("--out", default=None, help="JSON report path (default: sim/validation/)")
    args = ap.parse_args()

    real = common.load_json(args.real)
    rebuilt = common.load_json(args.rebuilt)
    if real is None or rebuilt is None:
        print("ERROR: could not load one of the snapshots")
        return 1

    report = compare(real, rebuilt)
    fails = [c for c in report["checks"] if not c["ok"]]
    for c in report["checks"]:
        mark = "PASS" if c["ok"] else "FAIL"
        if not c["ok"]:
            print(f"  {mark}  {c['name']:<40} {c['detail']}")
    print(f"\ngolden diff: {len(report['checks']) - len(fails)}/{len(report['checks'])} "
          f"checks passed -> {'PASS' if report['pass'] else 'FAIL'}")

    out = args.out or os.path.join(_HERE, "sim", "validation",
                                   f"V2_{real.get('date', 'unknown')}_{real.get('session','')}.json")
    common.save_json(out, report)
    print(f"report: {out}")
    common.log_run("golden_diff.py", sys.argv[1:], report["pass"],
                   f"{len(fails)} failed checks")
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
