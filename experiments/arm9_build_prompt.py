"""Arm 9 — Time Traveler prompt builder. Arm 2's harness + mechanical base rates.

Spec: experiments/design/ARM9_TIME_TRAVELER.md. Reuses Arm 2's builder (imported,
not copied) and appends a HISTORY block per candidate.

Usage: python experiments/arm9_build_prompt.py --snapshot <path>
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
import arm2_build_prompt as arm2b
import baserates

ARM = "arm9"

ANSWER_SCHEMA_ARM9 = arm2b.ANSWER_SCHEMA_ARM2.rstrip()[:-1].rstrip().rstrip(",") + """,
  "base_rate_agrees": true/false,   // the direction you picked has a favorable base rate (>50% wins of decided outcomes, n>=5)
  "override_argument": "<if base_rate_agrees is false: ONE sentence naming the specific fact that makes this instance different. Empty otherwise.>"
}"""


def _fmt_replay(r: dict) -> str:
    avg = f"{r['avg_return_pct']:+.1f}%" if r["avg_return_pct"] is not None else "n/a"
    return f"fired {r['n']}x -> {r['wins']}W/{r['losses']}L/{r['flat']}F, avg {avg}"


def build(snapshot_path: str) -> str | None:
    snapshot = common.load_snapshot(snapshot_path)
    if snapshot["session"] == "close":
        return arm2b.build(ARM, snapshot_path)  # close = review-only, same as arm2

    vixy = snapshot.get("vixy")
    depth = baserates.snapshot_day_count()
    rates: dict = {}   # ticker -> {sig, call, put}, filled as candidates render

    def extra(cand: dict) -> str:
        sig = baserates.signature(cand["row"], vixy)
        r = {"sig": sig, "call": baserates.replay(sig, "call"),
             "put": baserates.replay(sig, "put")}
        rates[cand["ticker"]] = r
        return "\n".join([
            "== HISTORY (mechanical replay of this exact setup signature) ==",
            f"{cand['ticker']} setup signature: {sig}",
            f"  As a CALL over next 5 sessions: {_fmt_replay(r['call'])}",
            f"  As a PUT  over next 5 sessions: {_fmt_replay(r['put'])}",
            f"  (History depth: {depth} trading days. Small n = weak evidence.)",
        ])

    path = arm2b.build(ARM, snapshot_path, answer_schema=ANSWER_SCHEMA_ARM9,
                       per_candidate_extra=extra)
    if path is not None:
        # Persist replay results next to the menu so arm9_apply can log them in meta
        common.save_json(
            os.path.join(common.prompts_dir(ARM),
                         f"{snapshot['date']}_{snapshot['session']}_baserates.json"),
            rates)
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 9 prompt builder (base-rate confrontation)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found - nothing to do.")
        common.log_run("arm9_build_prompt.py", sys.argv[1:], True, "no snapshot")
        return 0
    try:
        path = build(snapshot_path)
        common.log_run("arm9_build_prompt.py", sys.argv[1:], True,
                       os.path.basename(path) if path else "no prompt")
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm9_build_prompt.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
