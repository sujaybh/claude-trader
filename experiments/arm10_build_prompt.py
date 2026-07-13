"""Arm 10 — Two Rooms prompt builder. One prompt, answered independently by Claude
and Gemini; the merge step trades only agreements.

Spec: experiments/design/ARM10_TWO_ROOMS.md. Reuses Arm 2's builder verbatim with a
simplified per-candidate answer schema (the merge needs per-ticker comparisons).

Usage: python experiments/arm10_build_prompt.py --snapshot <path>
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

ARM = "arm10"

ANSWER_SCHEMA_ARM10 = """== YOUR ANSWER ==
Return exactly this JSON:
{
  "views": [
    {"ticker": "...", "view": "call" | "put" | "none",
     "conviction": "strong" | "lean",
     "reason": "<one line>"}
  ]
}
One entry per candidate ticker shown above. "none" means no directional edge."""


def build(snapshot_path: str) -> str | None:
    return arm2b.build(ARM, snapshot_path, answer_schema=ANSWER_SCHEMA_ARM10)


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 10 prompt builder (two rooms)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found - nothing to do.")
        common.log_run("arm10_build_prompt.py", sys.argv[1:], True, "no snapshot")
        return 0
    try:
        path = build(snapshot_path)
        common.log_run("arm10_build_prompt.py", sys.argv[1:], True,
                       os.path.basename(path) if path else "no prompt")
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm10_build_prompt.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
