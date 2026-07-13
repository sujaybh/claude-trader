"""Arm 2 — Menus + Checklists prompt builder. The reference LLM harness.

Spec: experiments/design/ARM2_MENUS.md. Arms 8/9/10 import the builders here —
menu construction, candidate features, and the prompt template live in one place.

Usage: python experiments/arm2_build_prompt.py --snapshot <path>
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
import fills
import ledger as ledger_mod
import pricing
import screener

ARM = "arm2"
MODEL = "claude"   # spec says gemini; no Gemini access yet — see arm2_apply.py
TOP_N = 4
DELTA_BAND = {"call": (0.40, 0.60), "put": (-0.60, -0.40)}

HEADER = """You are a careful options analyst. Read the data and answer with ONE JSON object and
nothing else. You may recommend at most ONE new trade, or PASS on everything.
A PASS is always acceptable and is the correct answer when no setup is clearly strong.
"""

ANSWER_SCHEMA_ARM2 = """== YOUR ANSWER ==
Return exactly this JSON shape:
{
  "pick": "<TICKER>-CALL" | "<TICKER>-PUT" | "PASS",
  "checklist": {
    "specific_catalyst": true/false,      // a NAMED event/news item, not "momentum"
    "catalyst_description": "<one line, or empty>",
    "trend_alignment": true/false,        // 5-day trend agrees with the direction
    "sector_confirmation": true/false,    // sector-relative move agrees
    "move_exceeds_expected": true/false,  // your thesis implies a move BIGGER than the expected move shown
    "no_imminent_binary": true/false      // no earnings/CPI/FOMC within 3 days that makes this a gamble
  },
  "thesis": "<two sentences max>"
}"""


def best_contract(chain: dict, direction: str):
    """Best menu contract: delta in band, tradeable, smallest spread. None if none."""
    lo, hi = DELTA_BAND[direction]
    cands = [c for c in (chain or {}).get("contracts", [])
             if c["type"] == direction and c.get("delta") is not None
             and lo <= c["delta"] <= hi and fills.is_tradeable(c)[0]]
    if not cands:
        return None
    return min(cands, key=lambda c: (c.get("ask") or 0) - (c.get("bid") or 0))


def _five_day_return(tdata: dict):
    bars = tdata.get("daily_bars") or []
    if len(bars) < 2 or not bars[0]["close"]:
        return None
    return (bars[-1]["close"] - bars[0]["close"]) / bars[0]["close"]


def build_candidates(snapshot: dict, screen: dict, top: int = TOP_N) -> list[dict]:
    """Top-N screener tickers with a tradeable menu side, plus per-ticker features.
    Tickers with no tradeable contract on either side are skipped (next rank fills in)."""
    calendar = events.load_calendar()
    out = []
    for row in screen["rows"]:
        if len(out) >= top:
            break
        ticker = row["ticker"]
        tdata = snapshot["tickers"].get(ticker)
        if not tdata:
            continue
        chain = (tdata.get("chains") or {}).get("medium")
        call, put = best_contract(chain, "call"), best_contract(chain, "put")
        if call is None and put is None:
            continue
        dte = events.days_to_event(ticker, snapshot["date"], calendar)
        out.append({
            "ticker": ticker,
            "rank": row["rank"],
            "row": row,
            "price": tdata.get("price"),
            "change_pct": tdata.get("change_pct"),
            "r5": _five_day_return(tdata),
            "rs_5d": row.get("rs_5d"),
            "expected_move": pricing.expected_move_pct(ticker, snapshot, "medium"),
            "expiry": (chain or {}).get("expiration"),
            "days_to_event": dte,
            "headlines": [n["headline"] for n in (tdata.get("news") or [])[:3]],
            "menu": {"call": call, "put": put},
        })
    return out


def render_portfolio_block(led: dict) -> str:
    lines = ["== PORTFOLIO =="]
    if not led["positions"]:
        lines.append("none")
    else:
        for p in led["positions"]:
            pnl_pct = ((p["mark"] - p["entry_price"]) / p["entry_price"] * 100
                       if p["entry_price"] else 0.0)
            lines.append(f"{p['id']}: {p['occ']} x{p['qty']}  entry {p['entry_price']:.2f}  "
                         f"mark {p['mark']:.2f} ({pnl_pct:+.1f}%)  expiry {p['expiry']}")
        if len(led["positions"]) >= common.MAX_OPEN_POSITIONS:
            lines.append("PORTFOLIO FULL - you may only answer PASS.")
    return "\n".join(lines)


def render_market_block(snapshot: dict) -> str:
    spy = snapshot["tickers"].get("SPY", {})
    spy_r5 = _five_day_return(spy)
    r5_str = f"{spy_r5 * 100:+.2f}%" if spy_r5 is not None else "n/a"
    return (f"== MARKET ==\n"
            f"Date: {snapshot['date']}  Session: {snapshot['session']}  "
            f"VIXY: {snapshot.get('vixy')}\n"
            f"SPY: {spy.get('price')} ({spy.get('change_pct')}%)  5-day: {r5_str}")


def _fmt_menu_line(ticker: str, direction: str, c: dict) -> str:
    label = f"{ticker}-{direction.upper()}:"
    return (f"  {label:<11} {c['occ']}  strike {c['strike']}  delta {c['delta']}  "
            f"bid {c['bid']} ask {c['ask']}  (cost/contract ${c['mid'] * 100:.0f})")


def render_candidate_block(cand: dict, extra: str = "") -> str:
    em = (f"+/-{cand['expected_move'] * 100:.1f}%" if cand["expected_move"] is not None
          else "n/a")
    r5 = f"{cand['r5'] * 100:+.2f}%" if cand["r5"] is not None else "n/a"
    rs = f"{cand['rs_5d'] * 100:+.2f}%" if cand["rs_5d"] is not None else "n/a"
    if cand["days_to_event"]:
        days, name = cand["days_to_event"]
        dte_str = f"{days} ({name})"
    else:
        dte_str = "none"
    lines = [f"--- {cand['ticker']} (screener rank {cand['rank']}) ---",
             f"Price: {cand['price']} ({cand['change_pct']}%)   5-day: {r5}   vs sector: {rs}",
             f"Expected move by {cand['expiry']}: {em}   Days to nearest known event: {dte_str}",
             "Recent headlines:"]
    if cand["headlines"]:
        lines += [f"- {h}" for h in cand["headlines"]]
    else:
        lines.append("- (none)")
    lines.append("Menu:")
    for direction in ("call", "put"):
        c = cand["menu"].get(direction)
        if c:
            lines.append(_fmt_menu_line(cand["ticker"], direction, c))
    if extra:
        lines.append(extra)
    return "\n".join(lines)


def build_prompt_text(snapshot: dict, candidates: list[dict], led: dict,
                      answer_schema: str = ANSWER_SCHEMA_ARM2,
                      per_candidate_extra=None) -> str:
    parts = [HEADER, render_portfolio_block(led), "", render_market_block(snapshot), "",
             "== CANDIDATES ==", ""]
    for cand in candidates:
        extra = per_candidate_extra(cand) if per_candidate_extra else ""
        parts.append(render_candidate_block(cand, extra))
        parts.append("")
    parts.append(answer_schema)
    return "\n".join(parts)


def menu_to_json(candidates: list[dict]) -> dict:
    """Map menu labels (TICKER-CALL / TICKER-PUT) to their contracts for the apply step."""
    menu = {}
    for cand in candidates:
        for direction in ("call", "put"):
            c = cand["menu"].get(direction)
            if c:
                menu[f"{cand['ticker']}-{direction.upper()}"] = {
                    **c, "ticker": cand["ticker"], "screener_rank": cand["rank"]}
    return menu


def write_prompt_files(arm: str, snapshot: dict, prompt_text: str, menu: dict,
                       review: bool = False) -> str:
    date, session = snapshot["date"], snapshot["session"]
    pdir = common.prompts_dir(arm)
    stem = f"{date}_{session}_review" if review else f"{date}_{session}"
    prompt_path = os.path.join(pdir, f"{stem}_prompt.md")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write(prompt_text)
    if menu is not None:
        common.save_json(os.path.join(pdir, f"{date}_{session}_menu.json"), menu)
    return prompt_path


def build_close_review_prompt(arm: str, snapshot: dict, led: dict) -> str | None:
    """Close sessions: no new entries — only a position-review prompt if positions are
    open (thesis-broken early exits; fast_clock handles mechanical exits)."""
    if not led["positions"]:
        return None
    parts = [
        "You are reviewing open options positions at the market close. Mechanical stops,",
        "take-profits, and DTE exits are handled elsewhere - ONLY flag a position for",
        "early exit if its original thesis is clearly broken by today's data.",
        "Answer with ONE JSON object and nothing else.",
        "",
        render_portfolio_block(led), "", render_market_block(snapshot), "",
        "Recent headlines for held tickers:"]
    for p in led["positions"]:
        tdata = snapshot["tickers"].get(p["ticker"], {})
        for n in (tdata.get("news") or [])[:3]:
            parts.append(f"- [{p['ticker']}] {n['headline']}")
    parts += ["", "== YOUR ANSWER ==",
              "Return exactly this JSON shape:",
              '{',
              '  "close_ids": ["<position id>", ...],   // empty list if nothing to close',
              '  "reason": "<one line>"',
              '}']
    return "\n".join(parts)


def build(arm: str, snapshot_path: str, answer_schema: str = ANSWER_SCHEMA_ARM2,
          per_candidate_extra=None, top: int = TOP_N) -> str | None:
    """Shared build flow for arm2/arm9/arm10. Returns the prompt path or None."""
    snapshot = common.load_snapshot(snapshot_path)
    led = ledger_mod.load(arm)
    ledger_mod.mark_all(led, snapshot)
    ledger_mod.save(arm, led)

    if snapshot["session"] == "close":
        text = build_close_review_prompt(arm, snapshot, led)
        if text is None:
            print(f"{arm}: close session with no open positions - no prompt")
            return None
        path = write_prompt_files(arm, snapshot, text, None, review=True)
        print(f"{arm}: close review prompt -> {path}")
        return path

    screen = screener.load_screen(snapshot_path)
    candidates = build_candidates(snapshot, screen, top)
    if not candidates:
        print(f"{arm}: no candidates with tradeable menus - no prompt")
        return None
    text = build_prompt_text(snapshot, candidates, led, answer_schema, per_candidate_extra)
    path = write_prompt_files(arm, snapshot, text, menu_to_json(candidates))
    print(f"{arm}: prompt with {len(candidates)} candidates -> {path}")
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm 2 prompt builder (menus + checklists)")
    ap.add_argument("--snapshot", default=None, help="snapshot JSON (default: newest)")
    args = ap.parse_args()
    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("No snapshot found - nothing to do.")
        common.log_run("arm2_build_prompt.py", sys.argv[1:], True, "no snapshot")
        return 0
    try:
        path = build(ARM, snapshot_path)
        common.log_run("arm2_build_prompt.py", sys.argv[1:], True,
                       os.path.basename(path) if path else "no prompt")
        return 0
    except Exception as e:
        import traceback
        traceback.print_exc()
        common.log_run("arm2_build_prompt.py", sys.argv[1:], False, f"{type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
