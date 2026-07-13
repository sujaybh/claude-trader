"""Arm 7 — The Mirror. Fade every directional trade Arm 0 (the control) opens.

Spec: experiments/design/ARM7_MIRROR.md. Pure code — a transform of Arm 0's exported
decisions. Run AFTER Arm 0's session completes.

Usage: python experiments/arm7_mirror.py --snapshot <path>
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse

import common
import fills
import ledger as ledger_mod
from arm1_coinflip import select_contract

ARM = "arm7"
INVERT = {"buy_call": "put", "buy_put": "call"}


def _processed_path() -> str:
    return os.path.join(common.arm_dir(ARM), "processed.json")


def run(snapshot_path: str) -> None:
    snapshot = common.load_snapshot(snapshot_path)
    date, session = snapshot["date"], snapshot["session"]

    led = ledger_mod.load(ARM)
    processed: list[str] = common.load_json(_processed_path(), [])
    arm0_dir = common.decisions_dir("arm0")

    todays = sorted(fn for fn in os.listdir(arm0_dir)
                    if fn.startswith(f"{date}_{session}_") and fn.endswith(".json")
                    and fn not in processed)
    if not todays:
        print(f"arm7: no new arm0 decisions for {date} {session} - nothing to do")
        return

    mirrored_tickers: set[str] = set()
    for fn in todays:
        dec = common.load_json(os.path.join(arm0_dir, fn), {})
        processed.append(fn)
        action = dec.get("action")
        ticker = dec.get("ticker") or "UNKNOWN"

        if action not in INVERT:
            continue  # holds/sells are not mirrored

        if ticker in mirrored_tickers:
            common.write_decision(ARM, date, session, ticker, "none",
                                  "skipped_duplicate",
                                  rationale="second arm0 entry for this ticker this session",
                                  meta={"mirrored_file": fn}, suffix="dup")
            print(f"arm7: {ticker} duplicate arm0 entry - skipped")
            continue

        inverted = INVERT[action]
        mirrored_tickers.add(ticker)

        if len(led["positions"]) >= common.MAX_OPEN_POSITIONS:
            common.write_decision(ARM, date, session, ticker, "none", "pass",
                                  rationale="cap",
                                  meta={"mirrored_file": fn,
                                        "arm0_direction": action, "inverted_to": inverted})
            print(f"arm7: at position cap - pass on {ticker}")
            continue

        chain = (snapshot["tickers"].get(ticker, {}).get("chains") or {}).get("medium")
        contract = select_contract(chain, inverted)
        ok, reason = fills.is_tradeable(contract) if contract else (False, "no contract in delta band")
        if not ok:
            common.write_decision(ARM, date, session, ticker, "none", "rejected",
                                  direction=inverted,
                                  occ=contract["occ"] if contract else None,
                                  rationale=f"untradeable inverted contract: {reason}",
                                  meta={"mirrored_file": fn,
                                        "arm0_direction": action, "inverted_to": inverted})
            print(f"arm7: {ticker} inverted {inverted} rejected ({reason})")
            continue

        qty = common.standard_qty(contract["mid"])
        if qty < 1:
            common.write_decision(ARM, date, session, ticker, "none", "rejected",
                                  direction=inverted, occ=contract["occ"],
                                  rationale="1 contract exceeds cost cap",
                                  meta={"mirrored_file": fn,
                                        "arm0_direction": action, "inverted_to": inverted})
            continue

        fill = fills.fill_price(contract, "buy")
        pos = ledger_mod.open_position(led, contract, qty, fill, date,
                                       f"{date}_{session}_{ticker}.json")
        if pos is None:
            continue
        common.write_decision(
            ARM, date, session, ticker, "none",
            "buy_call" if inverted == "call" else "buy_put",
            direction=inverted, occ=contract["occ"], qty=qty,
            rationale=f"fade arm0 {action} on {ticker}",
            meta={"mirrored_file": fn, "arm0_direction": action,
                  "inverted_to": inverted, "fill": fill, "position_id": pos["id"]})
        print(f"arm7: OPENED {contract['occ']} x{qty} @ {fill} "
              f"(fading arm0 {action} on {ticker})")

    common.save_json(_processed_path(), processed)
    ledger_mod.save(ARM, led)


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 7 mirror session (run after Arm 0)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found - nothing to do.")
        common.log_run("arm7_mirror.py", sys.argv[1:], True, "no snapshot")
        return 0
    try:
        run(snapshot_path)
        common.log_run("arm7_mirror.py", sys.argv[1:], True, os.path.basename(snapshot_path))
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm7_mirror.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
