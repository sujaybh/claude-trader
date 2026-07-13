"""Arm 8 weekend slow clock — settle due beliefs, compute Brier, rebuild calibration.

Spec: experiments/design/ARM8_SNIPERS_LEDGER.md. Run Saturdays.
A claim 'TICKER closes above X on or before DATE' settles pathwise: outcome 1 if ANY
archived snapshot dated in [created, settles] shows the close on the right side of the
threshold (the regex guarantees this check is mechanical).

Usage: python experiments/arm8_settle.py
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import re
from datetime import datetime

import common
import arm8_beliefs as bm


def _price_history() -> dict:
    """{date: {ticker: price}} across ALL archived snapshots (open and close;
    close overwrites open for the same date, being later in the day)."""
    hist: dict = {}
    if not os.path.isdir(common.SNAPSHOTS_DIR):
        return hist
    pat = re.compile(r"^(\d{4}-\d{2}-\d{2})_(open|close)\.json$")
    files = sorted(fn for fn in os.listdir(common.SNAPSHOTS_DIR) if pat.match(fn))
    for fn in files:
        m = pat.match(fn)
        snap = common.load_json(os.path.join(common.SNAPSHOTS_DIR, fn), {})
        day = hist.setdefault(m.group(1), {})
        for t, d in (snap.get("tickers") or {}).items():
            if d.get("price"):
                day[t] = d["price"]
    return hist


def _settle_outcome(belief: dict, hist: dict) -> int | None:
    parsed = bm.parse_claim(belief["claim"])
    if parsed is None:
        return None
    ticker, side, threshold, _deadline = parsed
    start = belief.get("created") or "0000-00-00"
    end = belief["settles"]
    in_window = [d for d in sorted(hist) if start <= d <= end and ticker in hist[d]]
    if not in_window:
        # Sparse archive: fall back to the most recent snapshot (spec behavior)
        with_ticker = [d for d in sorted(hist) if ticker in hist[d]]
        if not with_ticker:
            return None
        in_window = [with_ticker[-1]]
    for date in in_window:
        price = hist[date][ticker]
        if side == "above" and price > threshold:
            return 1
        if side == "below" and price < threshold:
            return 1
    return 0


def _rebuild_calibration(data: dict) -> None:
    settled = [b for b in data["beliefs"] if b["status"] == "settled"]
    buckets: dict = {}
    briers = []
    anti_briers = []
    for b in settled:
        briers.append(b["brier"])
        name = bm.bucket_name(b["prob"])
        if name:
            bk = buckets.setdefault(name, {"n": 0, "hits": 0})
            bk["n"] += 1
            bk["hits"] += b["outcome"]
        if b.get("anti_brier") is not None:
            anti_briers.append(b["anti_brier"])
    for bk in buckets.values():
        bk["freq"] = round(bk["hits"] / bk["n"], 3)
    if anti_briers:
        buckets["anti"] = {"n": len(anti_briers),
                           "brier_mean": round(sum(anti_briers) / len(anti_briers), 4)}
    data["calibration"] = {
        "n_settled": len(settled),
        "brier_mean": round(sum(briers) / len(briers), 4) if briers else None,
        "buckets": buckets,
    }


def settle() -> None:
    data = bm.load_beliefs()
    today = datetime.now(common.ET).strftime("%Y-%m-%d")
    hist = _price_history()

    settled_now, expired_now = [], []
    for b in data["beliefs"]:
        if b["status"] != "open":
            continue
        age = (common.parse_date(today) - common.parse_date(b["created"])).days
        if b["settles"] < today:
            outcome = _settle_outcome(b, hist)
            if outcome is None:
                b["status"] = "expired"   # unparseable claim - should never pass apply
                expired_now.append(b)
                continue
            b["outcome"] = outcome
            b["brier"] = round((b["prob"] - outcome) ** 2, 4)
            # Anti-claim settled as the complement: anti-claims are free text, so the
            # mechanical reading is 'the claim did not resolve true'
            b["anti_brier"] = round((b["anti_prob"] - (1 - outcome)) ** 2, 4)
            b["status"] = "settled"
            settled_now.append(b)
        elif age > bm.BELIEF_MAX_AGE_DAYS:
            b["status"] = "expired"
            expired_now.append(b)

    _rebuild_calibration(data)
    bm.save_beliefs(data)

    print(f"arm8_settle report ({today})")
    print(f"  settled this run: {len(settled_now)}   expired: {len(expired_now)}")
    for b in settled_now:
        print(f"  {b['id']}: outcome={b['outcome']} brier={b['brier']}  {b['claim']}")
    cal = data["calibration"]
    print(f"  total settled: {cal['n_settled']}  mean Brier: {cal['brier_mean']}")
    for name, bk in sorted((cal.get("buckets") or {}).items()):
        if name == "anti":
            print(f"    anti-claims: n={bk['n']} mean Brier {bk['brier_mean']}")
        else:
            print(f"    {name}: n={bk['n']} realized freq {bk['freq']}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 8 weekend settlement + calibration")
    ap.parse_args()
    try:
        settle()
        common.log_run("arm8_settle.py", sys.argv[1:], True, "")
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm8_settle.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
