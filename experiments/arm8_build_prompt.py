"""Arm 8 — Sniper's Ledger prompt builder. Only fires inside event windows.

Spec: experiments/design/ARM8_SNIPERS_LEDGER.md. No window -> no prompt is even
generated (the normal case, zero tokens).

Usage: python experiments/arm8_build_prompt.py --snapshot <path>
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
import events
import arm2_build_prompt as arm2b
import arm8_beliefs as beliefs_mod
import ledger as ledger_mod
import screener

ARM = "arm8"

HEADER = """You are an event-driven options analyst keeping a ledger of settleable beliefs.
Trading is ONLY allowed around named events; every trade must express a belief.
Read the data and answer with ONE JSON object and nothing else.
Passing (no new beliefs, no trades) is always acceptable.
"""


def answer_schema(next_ids: list[str]) -> str:
    return f"""== YOUR ANSWER ==
Return exactly this JSON shape:
{{
  "belief_updates": [
    {{"id": "<open belief id>", "update": "confirmed" | "weakened" | "falsified",
     "reason": "<one line>"}}
  ],
  "new_beliefs": [
    {{"claim": "<TICKER> closes above|below <number> on or before <YYYY-MM-DD>",
     "prob": 0.55,
     "anti_claim": "<one line stating the opposite outcome and why it could happen>",
     "anti_prob": 0.25,
     "falsifier": "<one line: what evidence would kill this belief>",
     "event": {{"ticker": "<TICKER>", "date": "<YYYY-MM-DD>", "type": "earnings|CPI|FOMC|NFP|iv_kink"}},
     "settles": "<YYYY-MM-DD, at most 14 days out>"}}
  ],
  "trades": [
    {{"belief_id": "<id>", "pick": "<TICKER>-CALL" | "<TICKER>-PUT" | "PASS"}}
  ]
}}
Rules:
- belief_updates: one entry per OPEN belief shown above (may be empty if none are open).
- new_beliefs: 0-2. The claim MUST match the exact pattern shown - it is enforced by a
  regex on apply. If you create new beliefs they will get ids {next_ids[0]} and {next_ids[1]}.
- trades: 0-1. A trade MUST reference a belief id (an open one or a new id above)."""


def windowed_tickers(snapshot: dict, screen: dict) -> list[dict]:
    """Screener rows for tickers inside an event window (calendar or IV-kink alert)."""
    calendar = events.load_calendar()
    date = snapshot["date"]
    out = []
    for row in screen["rows"]:
        if events.in_window(row["ticker"], date, calendar) or events.iv_kink_alert(row):
            out.append(row)
    return out


def build(snapshot_path: str) -> str | None:
    snapshot = common.load_snapshot(snapshot_path)

    if snapshot["session"] == "close":
        return arm2b.build(ARM, snapshot_path)  # review-only at close, same as arm2

    screen = screener.load_screen(snapshot_path)
    rows = windowed_tickers(snapshot, screen)
    if not rows:
        print("arm8: no windows, no prompt")
        return None

    pseudo_screen = {"rows": rows}
    candidates = arm2b.build_candidates(snapshot, pseudo_screen, top=len(rows))
    if not candidates:
        print("arm8: windows active but no tradeable menus - no prompt")
        return None

    calendar = events.load_calendar()
    beliefs = beliefs_mod.load_beliefs()
    next_ids = beliefs_mod.next_belief_ids(beliefs)
    led = ledger_mod.load(ARM)
    ledger_mod.mark_all(led, snapshot)
    ledger_mod.save(ARM, led)

    def event_extra(cand: dict) -> str:
        dte = events.days_to_event(cand["ticker"], snapshot["date"], calendar)
        row = cand["row"]
        lines = []
        if dte:
            days, name = dte
            when = f"T-{days}" if days >= 0 else f"T+{-days}"
            lines.append(f"EVENT WINDOW: {name} ({when}, event date "
                         f"{'known' if dte else 'unknown'})")
        if events.iv_kink_alert(row):
            lines.append(f"IV-KINK ALERT: medium-vs-long IV kink {row['iv_kink']:+.3f} "
                         f"suggests an event between the two expiries")
        # top 5 headlines (candidate block already shows 3; add the next 2)
        tdata = snapshot["tickers"].get(cand["ticker"], {})
        more = [n["headline"] for n in (tdata.get("news") or [])[3:5]]
        lines += [f"- {h}" for h in more]
        return "\n".join(lines)

    parts = [HEADER,
             arm2b.render_portfolio_block(led), "",
             arm2b.render_market_block(snapshot), "",
             beliefs_mod.render_beliefs_block(beliefs), "",
             "== EVENT-WINDOW CANDIDATES ==", ""]
    for cand in candidates:
        parts.append(arm2b.render_candidate_block(cand, event_extra(cand)))
        parts.append("")
    parts.append(answer_schema(next_ids))

    path = arm2b.write_prompt_files(ARM, snapshot, "\n".join(parts),
                                    arm2b.menu_to_json(candidates))
    print(f"arm8: prompt with {len(candidates)} windowed candidates -> {path}")
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 8 prompt builder (event windows only)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found - nothing to do.")
        common.log_run("arm8_build_prompt.py", sys.argv[1:], True, "no snapshot")
        return 0
    try:
        path = build(snapshot_path)
        common.log_run("arm8_build_prompt.py", sys.argv[1:], True,
                       os.path.basename(path) if path else "no windows")
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm8_build_prompt.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
