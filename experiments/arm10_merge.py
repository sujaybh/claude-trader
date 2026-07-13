"""Arm 10 — merge both rooms' responses, apply the agreement rule, trade or stand down.

Spec: experiments/design/ARM10_TWO_ROOMS.md. Runs only when BOTH response files exist;
logs every comparison (the agreement-rate time series is the arm's second product).

Close-session review responses: a position closes only if BOTH rooms list its id
(consensus philosophy applied to thesis-broken exits; mechanical exits stay with
fast_clock either way).

Usage: python experiments/arm10_merge.py [--snapshot <path>]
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
import arm2_apply as arm2a

ARM = "arm10"
# Two rooms are currently BOTH Claude (separate isolated subagent contexts) until
# Gemini access exists. The agreement signal is same-model consistency, not
# cross-model agreement — interpret accordingly. Room B still writes the
# _response_gemini.json filename so the plumbing is unchanged when Gemini arrives.
MODEL = "claude+claude"

_PROMPT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(open|close)(_review)?_prompt\.md$")
PRIORITY = {"AGREE-STRONG": 1, "AGREE": 2}


def _find_pending_prompt():
    """Newest prompt whose date/session has no decision yet.
    Returns (stem, date, session, is_review) or None."""
    pdir = common.prompts_dir(ARM)
    cands = []
    for fn in os.listdir(pdir):
        m = _PROMPT_RE.match(fn)
        if not m:
            continue
        date, session, review = m.group(1), m.group(2), bool(m.group(3))
        if common.has_decision(ARM, date, session):
            continue
        stem = fn[:-len("_prompt.md")]
        cands.append((os.path.getmtime(os.path.join(pdir, fn)), stem, date, session, review))
    if not cands:
        return None
    cands.sort()
    return cands[-1][1:]


def _classify(cv: dict, gv: dict) -> str:
    c, g = cv.get("view", "none"), gv.get("view", "none")
    if c == "none" and g == "none":
        return "AGREE-NONE"
    if c == g:
        if cv.get("conviction") == "strong" and gv.get("conviction") == "strong":
            return "AGREE-STRONG"
        return "AGREE"
    return "DISAGREE"


def _append_agreement_log(rows: list[dict]) -> None:
    path = os.path.join(common.arm_dir(ARM), "agreement_log.jsonl")
    with open(path, "a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


def merge(snapshot_path: str | None) -> int:
    pending = _find_pending_prompt()
    if pending is None:
        print("arm10: no unmerged prompts - nothing to do")
        return 0
    stem, date, session, is_review = pending
    pdir = common.prompts_dir(ARM)
    claude_path = os.path.join(pdir, f"{stem}_response_claude.json")
    gemini_path = os.path.join(pdir, f"{stem}_response_gemini.json")

    missing = [os.path.basename(p) for p in (claude_path, gemini_path)
               if not os.path.exists(p)]
    if missing:
        print(f"arm10: waiting on responses: {', '.join(missing)}")
        return 0

    claude = arm2a.parse_response(claude_path)
    gemini = arm2a.parse_response(gemini_path)
    snapshot = arm2a._snapshot_for(date, session,
                                   snapshot_path or common.newest_snapshot())

    if is_review:
        c_ids = set(claude.get("close_ids") or [])
        g_ids = set(gemini.get("close_ids") or [])
        agreed = sorted(c_ids & g_ids)
        reason = (f"claude: {claude.get('reason', '')} | gemini: {gemini.get('reason', '')}")
        if agreed:
            arm2a.apply_close_review(ARM, MODEL, snapshot,
                                     {"close_ids": agreed, "reason": reason},
                                     date, session)
        else:
            common.write_decision(ARM, date, session, "NONE", MODEL, "pass",
                                  rationale="close review: no consensus exit",
                                  meta={"claude_close_ids": sorted(c_ids),
                                        "gemini_close_ids": sorted(g_ids), "review": True})
            print("arm10: close review - no consensus exit")
        return 0

    c_views = {v["ticker"]: v for v in claude.get("views", []) if v.get("ticker")}
    g_views = {v["ticker"]: v for v in gemini.get("views", []) if v.get("ticker")}
    menu = common.load_json(os.path.join(pdir, f"{date}_{session}_menu.json"), {})
    ranks = {c.get("ticker"): c.get("screener_rank", 99) for c in menu.values()}

    comparisons, log_rows = [], []
    for ticker in sorted(set(c_views) | set(g_views), key=lambda t: ranks.get(t, 99)):
        cv, gv = c_views.get(ticker, {}), g_views.get(ticker, {})
        agreement = _classify(cv, gv) if (cv and gv) else "DISAGREE"
        comparisons.append({"ticker": ticker, "claude": cv, "gemini": gv,
                            "agreement": agreement})
        log_rows.append({"date": date, "session": session, "ticker": ticker,
                         "claude": f"{cv.get('view')}/{cv.get('conviction')}",
                         "gemini": f"{gv.get('view')}/{gv.get('conviction')}",
                         "agreement": agreement})
        print(f"arm10: {ticker:<6} claude={cv.get('view')}/{cv.get('conviction')} "
              f"gemini={gv.get('view')}/{gv.get('conviction')} -> {agreement}")
    _append_agreement_log(log_rows)

    tradeable = [c for c in comparisons if c["agreement"] in PRIORITY]
    tradeable.sort(key=lambda c: (PRIORITY[c["agreement"]], ranks.get(c["ticker"], 99)))

    if not tradeable:
        common.write_decision(ARM, date, session, "NONE", MODEL, "pass",
                              rationale="no cross-model agreement",
                              meta={"all_comparisons": comparisons})
        print("arm10: no agreement - pass")
        return 0

    best = tradeable[0]
    ticker, direction = best["ticker"], best["claude"]["view"]
    meta = {"claude_view": best["claude"], "gemini_view": best["gemini"],
            "agreement": best["agreement"], "all_comparisons": comparisons,
            "thesis": f"consensus {direction} on {ticker} ({best['agreement']})"}
    arm2a.execute_pick(ARM, MODEL, snapshot, f"{ticker}-{direction.upper()}",
                       menu, date, session, meta)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 10 merge (agreement rule)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    try:
        rc = merge(args.snapshot)
        common.log_run("arm10_merge.py", sys.argv[1:], True, "")
        return rc
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm10_merge.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
