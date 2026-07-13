"""The virtual book — one JSON ledger per arm at experiments/arms/{arm}/ledger.json.

Spec: experiments/design/01_FOUNDATION.md section 4.
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import common
import pricing
from common import (MAX_OPEN_POSITIONS, MAX_POSITION_COST, STARTING_CASH,
                    parse_occ_full)

EXIT_REASONS = ("stop_loss", "take_profit", "dte_exit", "expired", "decision")


def _ledger_path(arm: str) -> str:
    return os.path.join(common.arm_dir(arm), "ledger.json")


def new_ledger(arm: str) -> dict:
    return {"arm": arm, "cash": STARTING_CASH, "positions": [], "closed": [],
            "equity_curve": []}


def load(arm: str) -> dict:
    path = _ledger_path(arm)
    ledger = common.load_json(path)
    if ledger is None:
        ledger = new_ledger(arm)
        common.save_json(path, ledger)
    return ledger


def save(arm: str, ledger: dict) -> None:
    common.save_json(_ledger_path(arm), ledger)


def _next_position_id(ledger: dict, date: str, ticker: str) -> str:
    compact = date.replace("-", "")
    existing = {p["id"] for p in ledger["positions"]} | {p["id"] for p in ledger["closed"]}
    n = 1
    while f"{ledger['arm']}-{compact}-{ticker}-{n}" in existing:
        n += 1
    return f"{ledger['arm']}-{compact}-{ticker}-{n}"


def open_position(ledger: dict, contract: dict, qty: int, fill: float, date: str,
                  decision_file: str):
    """Deducts fill*100*qty from cash, appends the position, returns it.
    Refuses (returns None, prints why) at 2 open positions, cost > $5,000, or cost > cash."""
    parsed = parse_occ_full(contract["occ"])
    if parsed is None:
        print(f"[{ledger['arm']}] REFUSED open: unparseable OCC {contract.get('occ')}")
        return None
    ticker, opt_type, expiry, strike = parsed

    cost = round(fill * 100 * qty, 2)
    if len(ledger["positions"]) >= MAX_OPEN_POSITIONS:
        print(f"[{ledger['arm']}] REFUSED open {contract['occ']}: already "
              f"{MAX_OPEN_POSITIONS} open positions")
        return None
    if cost > MAX_POSITION_COST:
        print(f"[{ledger['arm']}] REFUSED open {contract['occ']}: cost ${cost:.0f} > "
              f"${MAX_POSITION_COST:.0f} cap")
        return None
    if cost > ledger["cash"]:
        print(f"[{ledger['arm']}] REFUSED open {contract['occ']}: cost ${cost:.0f} > "
              f"cash ${ledger['cash']:.0f}")
        return None

    position = {
        "id": _next_position_id(ledger, date, ticker),
        "occ": contract["occ"], "ticker": ticker,
        "type": opt_type, "strike": strike, "expiry": expiry,
        "qty": qty, "entry_price": fill, "entry_date": date,
        "mark": fill, "mark_date": date,
        "decision_file": decision_file,
    }
    ledger["cash"] = round(ledger["cash"] - cost, 2)
    ledger["positions"].append(position)
    return position


def close_position(ledger: dict, position_id: str, fill: float, date: str, reason: str):
    """Adds fill*100*qty to cash, moves position to closed with realized pnl."""
    pos = next((p for p in ledger["positions"] if p["id"] == position_id), None)
    if pos is None:
        print(f"[{ledger['arm']}] close_position: {position_id} not found")
        return None
    proceeds = round(fill * 100 * pos["qty"], 2)
    ledger["cash"] = round(ledger["cash"] + proceeds, 2)
    ledger["positions"].remove(pos)
    closed = dict(pos)
    closed.update({
        "exit_price": fill, "exit_date": date, "exit_reason": reason,
        "pnl": round((fill - pos["entry_price"]) * 100 * pos["qty"], 2),
    })
    ledger["closed"].append(closed)
    return closed


def mark_all(ledger: dict, snapshot: dict) -> None:
    """Update every position's mark via pricing.mark_contract; append one equity point
    per date (overwrite same-date)."""
    date = snapshot["date"]
    for pos in ledger["positions"]:
        mark = pricing.mark_contract(pos["occ"], snapshot)
        if mark is not None:
            pos["mark"] = mark
            pos["mark_date"] = date
    equity = round(ledger["cash"] +
                   sum(p["mark"] * 100 * p["qty"] for p in ledger["positions"]), 2)
    curve = ledger["equity_curve"]
    if curve and curve[-1]["date"] == date:
        curve[-1]["equity"] = equity
    else:
        curve.append({"date": date, "equity": equity})


def _selftest() -> bool:
    arm = "selftest"
    led = new_ledger(arm)
    contract = {"occ": "SPY260713C00745000", "type": "call", "strike": 745.0,
                "bid": 5.10, "ask": 5.25, "mid": 5.175}
    snapshot = {"date": "2026-07-08", "tickers": {"SPY": {
        "price": 746.0,
        "chains": {"medium": {"expiration": "2026-07-13", "dte": 5, "contracts": [
            {"occ": "SPY260713C00745000", "type": "call", "strike": 745.0,
             "bid": 5.40, "ask": 5.60, "mid": 5.50, "iv": 0.18}]}}}}}

    pos = open_position(led, contract, 2, 5.18, "2026-07-07", "selftest.json")
    assert pos is not None, "open_position returned None"
    assert led["cash"] == STARTING_CASH - 5.18 * 100 * 2, f"cash {led['cash']}"

    mark_all(led, snapshot)
    assert led["positions"][0]["mark"] == 5.50, f"mark {led['positions'][0]['mark']}"
    assert led["equity_curve"][-1]["equity"] == round(led["cash"] + 5.50 * 100 * 2, 2)

    closed = close_position(led, pos["id"], 5.50, "2026-07-08", "decision")
    assert closed["pnl"] == round((5.50 - 5.18) * 200, 2), f"pnl {closed['pnl']}"
    assert not led["positions"] and len(led["closed"]) == 1
    assert led["cash"] == round(STARTING_CASH + closed["pnl"], 2), f"cash {led['cash']}"

    # Refusal paths
    assert open_position(led, contract, 100, 5.18, "2026-07-08", "x.json") is None, \
        "cost cap not enforced"
    print("PASS")
    return True


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="League virtual book")
    ap.add_argument("--selftest", action="store_true", help="open->mark->close cycle on a fake contract")
    args = ap.parse_args()
    if args.selftest:
        try:
            ok = _selftest()
        except AssertionError as e:
            print(f"FAIL: {e}")
            ok = False
        common.log_run("ledger.py", sys.argv[1:], ok, "selftest")
        sys.exit(0 if ok else 1)
    ap.print_help()
