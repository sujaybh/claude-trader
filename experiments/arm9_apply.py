"""Arm 9 — apply with the base-rate gate on top of Arm 2's checklist gate.

Spec: experiments/design/ARM9_TIME_TRAVELER.md. If base_rate_agrees is false, the
trade needs checklist score >= 6 AND a non-empty override_argument; the override and
the full replay results are logged in decision meta — that comparison (override trades
vs base-rate-aligned trades) is this arm's entire scientific payload.

Usage: python experiments/arm9_apply.py [--snapshot <path>]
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

ARM = "arm9"
# Spec assigns arm9 to Gemini; running on Claude until Gemini access exists.
MODEL = "claude"
BASE_MIN_SCORE = 5
OVERRIDE_MIN_SCORE = 6


def _load_baserates() -> dict:
    """Base rates persisted by arm9_build_prompt for the pending response's session."""
    pending = arm2a.find_pending_response(ARM)
    if pending is None:
        return {}
    _path, date, session, _review = pending
    return common.load_json(os.path.join(common.prompts_dir(ARM),
                                         f"{date}_{session}_baserates.json"), {})


def make_gate(base_rates: dict):
    def gate(response: dict, score: int):
        agrees = response.get("base_rate_agrees")
        if agrees is None:
            agrees = True  # no evidence = no objection (bootstrap weeks)
        override = (response.get("override_argument") or "").strip()
        pick = (response.get("pick") or "")
        ticker = pick.split("-")[0] if "-" in pick else pick
        note = {
            "base_rate_agrees": bool(agrees),
            "override_argument": override,
            "base_rates": base_rates.get(ticker) or base_rates,
        }
        if agrees:
            return True, BASE_MIN_SCORE, note
        if not override:
            print(f"{ARM}: base rate disagrees and no override argument - gated")
            return False, OVERRIDE_MIN_SCORE, note
        return True, OVERRIDE_MIN_SCORE, note
    return gate


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 9 apply (checklist gate + base-rate gate)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    try:
        gate = make_gate(_load_baserates())
        rc = arm2a.apply(arm=ARM, model=MODEL, snapshot_path=args.snapshot,
                         min_score=BASE_MIN_SCORE, extra_gate=gate)
        common.log_run("arm9_apply.py", sys.argv[1:], True, "")
        return rc
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm9_apply.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
