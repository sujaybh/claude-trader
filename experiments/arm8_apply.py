"""Arm 8 — parse response, update the belief ledger, execute belief-linked trades.

Spec: experiments/design/ARM8_SNIPERS_LEDGER.md. Rules live HERE, not in the prompt:
claim regex, settles <= 14 days, mandatory anti-claim, calibrated-prob gate at 0.60.
Falsified beliefs force-close their linked positions via force_close.json (read by
fast_clock).

Usage: python experiments/arm8_apply.py [--snapshot <path>]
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
import arm2_apply as arm2a
import arm8_beliefs as bm

ARM = "arm8"
MODEL = "claude"


def _force_close_path() -> str:
    return os.path.join(common.arm_dir(ARM), "force_close.json")


def _add_force_close(position_ids: list[str]) -> None:
    if not position_ids:
        return
    existing = common.load_json(_force_close_path(), [])
    common.save_json(_force_close_path(),
                     sorted(set(existing) | set(position_ids)))


def _validate_new_belief(nb: dict, date: str) -> tuple[bool, str]:
    ok, reason = bm.validate_claim(nb.get("claim"))
    if not ok:
        return False, reason
    if not (nb.get("anti_claim") or "").strip():
        return False, "missing anti_claim"
    if nb.get("anti_prob") is None:
        return False, "missing anti_prob"
    if nb.get("prob") is None:
        return False, "missing prob"
    settles = nb.get("settles")
    try:
        gap = (common.parse_date(settles) - common.parse_date(date)).days
    except (TypeError, ValueError):
        return False, "bad settles date"
    if gap < 0 or gap > bm.MAX_SETTLE_DAYS:
        return False, f"settles must be 0-{bm.MAX_SETTLE_DAYS} days out (got {gap})"
    parsed = bm.parse_claim(nb["claim"])
    if parsed and parsed[3] != settles:
        # keep them consistent: the claim's own deadline wins
        nb["settles"] = parsed[3]
    return True, "ok"


def apply(snapshot_path: str | None) -> int:
    pending = arm2a.find_pending_response(ARM)
    if pending is None:
        print("arm8: no unapplied responses - nothing to do")
        return 0
    resp_path, date, session, is_review = pending
    print(f"arm8: applying {os.path.basename(resp_path)}")
    response = arm2a.parse_response(resp_path)
    snapshot = arm2a._snapshot_for(date, session,
                                   snapshot_path or common.newest_snapshot())

    if is_review or "close_ids" in response:
        arm2a.apply_close_review(ARM, MODEL, snapshot, response, date, session)
        return 0

    data = bm.load_beliefs()
    by_id = {b["id"]: b for b in data["beliefs"]}
    meta_log = {"belief_updates": [], "new_belief_ids": [], "rejected_claims": []}

    # 1. Belief updates -> evidence log; falsified -> force-close linked positions
    for upd in response.get("belief_updates") or []:
        b = by_id.get(upd.get("id"))
        if b is None or b["status"] != "open":
            continue
        update = upd.get("update")
        if update not in ("confirmed", "weakened", "falsified"):
            continue
        b.setdefault("evidence", []).append(
            {"date": date, "update": update, "reason": (upd.get("reason") or "")[:200]})
        meta_log["belief_updates"].append({"id": b["id"], "update": update})
        if update == "falsified":
            b["status"] = "falsified"
            _add_force_close(b.get("trades") or [])
            print(f"arm8: belief {b['id']} falsified"
                  + (f" - force-closing {b['trades']}" if b.get("trades") else ""))

    # 2. New beliefs — regex-validated; rejected claims are a model-quality signal
    new_ids = bm.next_belief_ids(data, count=max(2, len(response.get("new_beliefs") or [])))
    accepted_ids: list[str] = []
    for i, nb in enumerate((response.get("new_beliefs") or [])[:2]):
        ok, reason = _validate_new_belief(nb, date)
        if not ok:
            meta_log["rejected_claims"].append({"claim": nb.get("claim"), "reason": reason})
            print(f"arm8: REJECTED claim '{nb.get('claim')}' ({reason})")
            continue
        belief = {
            "id": new_ids[i], "created": date,
            "claim": nb["claim"], "prob": float(nb["prob"]),
            "anti_claim": nb["anti_claim"], "anti_prob": float(nb["anti_prob"]),
            "falsifier": nb.get("falsifier") or "",
            "event": nb.get("event") or {},
            "settles": nb["settles"],
            "status": "open", "outcome": None, "brier": None,
            "trades": [], "evidence": [],
        }
        data["beliefs"].append(belief)
        by_id[belief["id"]] = belief
        accepted_ids.append(belief["id"])
        meta_log["new_belief_ids"].append(belief["id"])
        print(f"arm8: new belief {belief['id']}: {belief['claim']} (prob {belief['prob']})")

    # 3. Trades — must reference a belief; gate on CALIBRATED probability
    traded = False
    for tr in (response.get("trades") or [])[:1]:
        pick = (tr.get("pick") or "PASS").strip()
        if pick.upper() == "PASS":
            continue
        belief = by_id.get(tr.get("belief_id"))
        if belief is None or belief["status"] != "open":
            common.write_decision(ARM, date, session, pick.split("-")[0], MODEL, "rejected",
                                  rationale=f"trade references unknown/closed belief "
                                            f"'{tr.get('belief_id')}'", meta=meta_log)
            print(f"arm8: trade rejected - belief '{tr.get('belief_id')}' not open")
            traded = True
            continue
        cal_prob = bm.calibrated_prob(belief["prob"], data.get("calibration") or {})
        if cal_prob < bm.TRADE_GATE_PROB:
            common.write_decision(ARM, date, session, pick.split("-")[0], MODEL, "gated",
                                  rationale=f"calibrated prob {cal_prob:.2f} < "
                                            f"{bm.TRADE_GATE_PROB:.2f}",
                                  meta={**meta_log, "belief_id": belief["id"],
                                        "raw_prob": belief["prob"],
                                        "calibrated_prob": cal_prob})
            print(f"arm8: gated - calibrated prob {cal_prob:.2f} < {bm.TRADE_GATE_PROB}")
            traded = True
            continue
        menu = common.load_json(os.path.join(common.prompts_dir(ARM),
                                             f"{date}_{session}_menu.json"), {})
        pos = arm2a.execute_pick(ARM, MODEL, snapshot, pick, menu, date, session,
                                 {**meta_log, "belief_id": belief["id"],
                                  "raw_prob": belief["prob"],
                                  "calibrated_prob": cal_prob,
                                  "thesis": belief["claim"]})
        if pos is not None:
            belief.setdefault("trades", []).append(pos["id"])
        traded = True

    if not traded:
        common.write_decision(ARM, date, session, "NONE", MODEL, "pass",
                              rationale="beliefs updated, no trade proposed",
                              meta=meta_log)
        print("arm8: no trade this session")

    bm.save_beliefs(data)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 8 apply (beliefs + calibrated-prob gate)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    try:
        rc = apply(args.snapshot)
        common.log_run("arm8_apply.py", sys.argv[1:], True, "")
        return rc
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm8_apply.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
