"""Arm 2 — parse the model's response, score the checklist IN CODE, gate, execute.

Spec: experiments/design/ARM2_MENUS.md step C. Arm 9 imports the plumbing here.

Usage: python experiments/arm2_apply.py [--snapshot <path>]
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
import re

import common
import fills
import ledger as ledger_mod
import pricing

ARM = "arm2"
# Spec assigns arm2 to Gemini; running on Claude until Gemini access exists.
# Keep this tag honest — it is stamped into every decision file.
MODEL = "claude"
MIN_SCORE = 5

_RESPONSE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(open|close)(_review)?_response\.json$")


def find_pending_response(arm: str):
    """Newest response file in the arm's prompts dir whose date/session has no decision
    yet. Returns (path, date, session, is_review) or None."""
    pdir = common.prompts_dir(arm)
    cands = []
    for fn in os.listdir(pdir):
        m = _RESPONSE_RE.match(fn)
        if not m:
            continue
        date, session, review = m.group(1), m.group(2), bool(m.group(3))
        if common.has_decision(arm, date, session):
            continue
        cands.append((os.path.getmtime(os.path.join(pdir, fn)),
                      os.path.join(pdir, fn), date, session, review))
    if not cands:
        return None
    cands.sort()
    return cands[-1][1:]


def parse_response(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.loads(common.strip_json_fences(f.read()))


def checklist_score(checklist: dict) -> int:
    """Code-computed score — never trust a model's self-score. Max 7."""
    b = lambda k: 1 if checklist.get(k) is True else 0
    return (2 * b("specific_catalyst") + 1 * b("trend_alignment")
            + 1 * b("sector_confirmation") + 2 * b("move_exceeds_expected")
            + 1 * b("no_imminent_binary"))


def _snapshot_for(date: str, session: str, fallback_path: str) -> dict:
    exact = os.path.join(common.SNAPSHOTS_DIR, f"{date}_{session}.json")
    if os.path.exists(exact):
        return common.load_snapshot(exact)
    print(f"WARNING: no snapshot {date}_{session}.json - using {os.path.basename(fallback_path)}")
    return common.load_snapshot(fallback_path)


def _find_snapshot_contract(snapshot: dict, occ: str):
    for tdata in snapshot.get("tickers", {}).values():
        for chain in (tdata.get("chains") or {}).values():
            for c in chain.get("contracts", []):
                if c.get("occ") == occ:
                    return c
    return None


def execute_pick(arm: str, model: str, snapshot: dict, pick: str, menu: dict,
                 date: str, session: str, meta: dict):
    """Menu lookup -> re-verify tradeability -> size -> fill -> book -> decision file.
    Returns the opened position or None (a decision file is written either way)."""
    contract = menu.get(pick)
    if contract is None:
        common.write_decision(arm, date, session, pick.split("-")[0] or "NONE", model,
                              "rejected", rationale=f"pick '{pick}' not in menu", meta=meta)
        print(f"{arm}: pick '{pick}' not in menu - rejected")
        return None
    ticker = contract.get("ticker") or pick.split("-")[0]

    live = _find_snapshot_contract(snapshot, contract["occ"]) or contract
    ok, reason = fills.is_tradeable(live)
    if not ok:
        common.write_decision(arm, date, session, ticker, model, "rejected",
                              direction=contract["type"], occ=contract["occ"],
                              rationale=f"untradeable at apply time: {reason}", meta=meta)
        print(f"{arm}: {contract['occ']} untradeable ({reason}) - rejected")
        return None

    qty = common.standard_qty(live["mid"])
    if qty < 1:
        common.write_decision(arm, date, session, ticker, model, "rejected",
                              direction=contract["type"], occ=contract["occ"],
                              rationale="1 contract exceeds cost cap", meta=meta)
        return None

    led = ledger_mod.load(arm)
    fill = fills.fill_price(live, "buy")
    pos = ledger_mod.open_position(led, live, qty, fill, date,
                                   f"{date}_{session}_{ticker}.json")
    if pos is None:
        common.write_decision(arm, date, session, ticker, model, "rejected",
                              direction=contract["type"], occ=contract["occ"],
                              rationale="ledger refused (cap/cash)", meta=meta)
        return None
    ledger_mod.save(arm, led)

    common.write_decision(
        arm, date, session, ticker, model,
        "buy_call" if contract["type"] == "call" else "buy_put",
        direction=contract["type"], occ=contract["occ"], qty=qty,
        rationale=(meta.get("thesis") or "")[:300],
        meta={**meta, "fill": fill, "position_id": pos["id"]})
    print(f"{arm}: OPENED {contract['occ']} x{qty} @ {fill} (pick {pick})")
    return pos


def apply_close_review(arm: str, model: str, snapshot: dict, response: dict,
                       date: str, session: str) -> None:
    close_ids = response.get("close_ids") or []
    reason = response.get("reason") or ""
    led = ledger_mod.load(arm)
    ledger_mod.mark_all(led, snapshot)
    closed_any = False
    for pid in close_ids:
        pos = next((p for p in led["positions"] if p["id"] == pid), None)
        if pos is None:
            print(f"{arm}: review close id '{pid}' not found - skipped")
            continue
        live = _find_snapshot_contract(snapshot, pos["occ"])
        if live and live.get("mid"):
            fill = fills.fill_price(live, "sell")
        else:
            mark = pos["mark"]
            fill = fills.fill_price({"bid": mark * 0.98, "ask": mark * 1.02, "mid": mark}, "sell")
        closed = ledger_mod.close_position(led, pid, fill, date, "decision")
        if closed:
            closed_any = True
            common.write_decision(arm, date, session, closed["ticker"], model,
                                  "sell_to_close", direction=closed["type"],
                                  occ=closed["occ"], qty=closed["qty"],
                                  rationale=reason[:300],
                                  meta={"position_id": pid, "fill": fill,
                                        "pnl": closed["pnl"], "review": True})
            print(f"{arm}: review CLOSED {closed['occ']} @ {fill} pnl ${closed['pnl']:+.0f}")
    if not closed_any:
        common.write_decision(arm, date, session, "NONE", model, "pass",
                              rationale=f"close review: nothing to close. {reason}"[:300],
                              meta={"review": True})
        print(f"{arm}: close review - nothing closed")
    ledger_mod.save(arm, led)


def apply(arm: str = ARM, model: str = MODEL, snapshot_path: str | None = None,
          min_score: int = MIN_SCORE, extra_gate=None) -> int:
    """Shared apply flow. extra_gate(response, score) -> (ok, min_score, note) lets
    Arm 9 tighten the gate; note is merged into decision meta."""
    snapshot_path = snapshot_path or common.newest_snapshot()
    pending = find_pending_response(arm)
    if pending is None:
        print(f"{arm}: no unapplied responses - nothing to do")
        return 0
    resp_path, date, session, is_review = pending
    print(f"{arm}: applying {os.path.basename(resp_path)}")
    response = parse_response(resp_path)
    snapshot = _snapshot_for(date, session, snapshot_path)

    if is_review or "close_ids" in response:
        apply_close_review(arm, model, snapshot, response, date, session)
        return 0

    pick = (response.get("pick") or "PASS").strip()
    checklist = response.get("checklist") or {}
    score = checklist_score(checklist)
    meta = {"checklist": checklist, "score": score,
            "thesis": response.get("thesis") or ""}

    if pick.upper() == "PASS":
        common.write_decision(arm, date, session, "NONE", model, "pass",
                              rationale=(response.get("thesis") or "model passed")[:300],
                              meta=meta)
        print(f"{arm}: model passed")
        return 0

    required = min_score
    if extra_gate is not None:
        ok, required, note = extra_gate(response, score)
        meta.update(note)
        if not ok:
            common.write_decision(arm, date, session, pick.split("-")[0], model, "gated",
                                  rationale="failed arm-specific gate", meta=meta)
            print(f"{arm}: gated (arm-specific gate)")
            return 0

    if score < required or not checklist.get("specific_catalyst"):
        common.write_decision(arm, date, session, pick.split("-")[0], model, "gated",
                              rationale=f"score {score} < {required} or no specific catalyst",
                              meta=meta)
        print(f"{arm}: gated (score {score}, required {required}, "
              f"catalyst={checklist.get('specific_catalyst')})")
        return 0

    menu = common.load_json(os.path.join(common.prompts_dir(arm),
                                         f"{date}_{session}_menu.json"), {})
    execute_pick(arm, model, snapshot, pick, menu, date, session, meta)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 2 apply (parse response, gate, execute)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    try:
        rc = apply(snapshot_path=args.snapshot)
        common.log_run("arm2_apply.py", sys.argv[1:], True, "")
        return rc
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm2_apply.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
