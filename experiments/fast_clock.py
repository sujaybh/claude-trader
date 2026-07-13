"""Code-only position management for ALL virtual books. Never calls an LLM.

Spec: experiments/design/01_FOUNDATION.md section 5.
Extra hook (ARM8 spec): positions listed in experiments/arms/arm8/force_close.json are
closed with reason "decision" (falsified-belief force close).

Usage: python experiments/fast_clock.py [--snapshot <path>]
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
from datetime import datetime

import common
import fills
import ledger as ledger_mod
import pricing
from common import STOP_LOSS_PCT, TAKE_PROFIT_PCT, VIRTUAL_ARMS, parse_date

SNAPSHOT_STALE_HOURS = 4


def _synthetic_sell_fill(mark: float) -> float:
    """Sell fill of the current mark via a synthetic contract with bid/ask = mark -/+ 2%."""
    contract = {"bid": round(mark * 0.98, 4), "ask": round(mark * 1.02, 4), "mid": mark}
    return fills.fill_price(contract, "sell")


def _load_force_close_ids() -> list[str]:
    path = os.path.join(common.arm_dir("arm8"), "force_close.json")
    data = common.load_json(path, [])
    return list(data) if isinstance(data, list) else []


def _clear_force_close(processed_ids: list[str]) -> None:
    path = os.path.join(common.arm_dir("arm8"), "force_close.json")
    remaining = [i for i in _load_force_close_ids() if i not in processed_ids]
    common.save_json(path, remaining)


def run(snapshot_path: str) -> None:
    snapshot = common.load_snapshot(snapshot_path)
    today = parse_date(snapshot["date"])
    date_str = snapshot["date"]
    print(f"fast_clock using snapshot {os.path.basename(snapshot_path)} "
          f"(date {date_str} {snapshot['session']})")

    force_ids = _load_force_close_ids()
    force_processed: list[str] = []

    for arm in VIRTUAL_ARMS:
        led = ledger_mod.load(arm)
        ledger_mod.mark_all(led, snapshot)

        actions = []
        for pos in list(led["positions"]):
            expiry = parse_date(pos["expiry"])
            dte = (expiry - today).days
            mark = pos["mark"]
            entry = pos["entry_price"]

            if arm == "arm8" and pos["id"] in force_ids:
                fill = _synthetic_sell_fill(mark)
                closed = ledger_mod.close_position(led, pos["id"], fill, date_str, "decision")
                force_processed.append(pos["id"])
            elif today >= expiry:
                fill = pricing.settle_expired(pos["occ"], snapshot)
                closed = ledger_mod.close_position(led, pos["id"], fill, date_str, "expired")
            elif dte <= 1:
                fill = _synthetic_sell_fill(mark)
                closed = ledger_mod.close_position(led, pos["id"], fill, date_str, "dte_exit")
            elif mark <= entry * (1 - STOP_LOSS_PCT):
                fill = _synthetic_sell_fill(mark)
                closed = ledger_mod.close_position(led, pos["id"], fill, date_str, "stop_loss")
            elif mark >= entry * (1 + TAKE_PROFIT_PCT):
                fill = _synthetic_sell_fill(mark)
                closed = ledger_mod.close_position(led, pos["id"], fill, date_str, "take_profit")
            else:
                pnl_pct = (mark - entry) / entry * 100 if entry else 0.0
                actions.append((pos["occ"], f"hold  mark={mark:.2f} ({pnl_pct:+.1f}%) dte={dte}"))
                continue
            if closed:
                actions.append((closed["occ"],
                                f"CLOSED {closed['exit_reason']} @ {closed['exit_price']:.2f} "
                                f"pnl ${closed['pnl']:+.0f}"))

        # Recompute equity after closes so the curve point reflects end state
        ledger_mod.mark_all(led, snapshot)
        ledger_mod.save(arm, led)

        equity = led["equity_curve"][-1]["equity"] if led["equity_curve"] else led["cash"]
        print(f"\n[{arm}]  cash=${led['cash']:,.0f}  open={len(led['positions'])}  "
              f"equity=${equity:,.0f}")
        for occ, msg in actions:
            print(f"    {occ:<22} {msg}")
        if not actions:
            print("    (no positions)")

    if force_processed:
        _clear_force_close(force_processed)
        print(f"\nforce_close processed: {force_processed}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Mark all virtual books, fire stops/TPs, settle expiries")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: most recent)")
    args = ap.parse_args()

    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found — nothing to do. Run freeze_snapshot.py first.")
        common.log_run("fast_clock.py", sys.argv[1:], True, "no snapshot - nothing to do")
        return 0

    # Staleness warning during market hours
    now = datetime.now(common.ET)
    age_h = (now.timestamp() - os.path.getmtime(snapshot_path)) / 3600
    if now.weekday() < 5 and 9 <= now.hour < 16 and age_h > SNAPSHOT_STALE_HOURS:
        print(f"WARNING: snapshot is {age_h:.1f}h old during market hours — proceeding anyway")

    try:
        run(snapshot_path)
        common.log_run("fast_clock.py", sys.argv[1:], True, os.path.basename(snapshot_path))
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("fast_clock.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
