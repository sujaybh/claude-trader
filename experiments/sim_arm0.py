"""Arm 0 sim adapter — batched mode (03_BACKTEST.md section 5.1).

Live Arm 0 runs the CLAUDE_TRADER.md pipeline against the real Alpaca paper account;
in the backtest it trades a virtual ledger.py book and its decisions come from 3-4
batched prompts/day: open = 2 subagents x 4 tickers, close = 1 subagent x 8 tickers.

Documented deviations from live Arm 0 (accepted, see design doc):
- tickers within a group share one context (live isolates per ticker)
- fast_clock manages the book at league levels (-30% stop matches live step3.py;
  the +40% TP and DTE<=1 exit are league rules live Arm 0 does not have)
- sizing is the league's standard_qty, not the model's requested contract count

MUST run with LEAGUE_DATA_DIR set (refuses otherwise — never touches the live tree).

Usage:
  python experiments/sim_arm0.py --build --snapshot <path>            # write prompt files
  python experiments/sim_arm0.py --apply --snapshot <path>            # consume responses
  python experiments/sim_arm0.py --auto-hold --snapshot <path>        # --no-llm dry runs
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

import common
import bt_common
import fills
import ledger as ledger_mod

ARM = "arm0"
MODEL = "claude"

# Live Arm 0 risk parameters (strategies/config.py + CLAUDE_TRADER.md close rule)
CONF_THRESHOLDS = {"short": 0.72, "medium": 0.60, "long": 0.55}
CLOSE_SESSION_NEW_ENTRY_CONF = 0.72
MAX_PER_STRATEGY = {"short": 1, "medium": 2, "long": 2}
ARM0_MAX_OPEN = 6          # replaces the league's 2-cap for arm0 only (2+2+1 headroom)
PROMPT_CHAIN_STRIKES = 16  # nearest strikes per chain shown in the prompt

STRATEGIES_FOR = lambda ticker: (["short", "medium", "long"] if ticker == "SPY"
                                 else ["medium", "long"])


def _require_sim():
    if not os.environ.get("LEAGUE_DATA_DIR"):
        print("REFUSED: sim_arm0.py only runs with LEAGUE_DATA_DIR set "
              "(it must never touch the live League tree)")
        sys.exit(1)


def _strategy_map_path() -> str:
    return os.path.join(common.arm_dir(ARM), "strategy_map.json")


def _load_strategy_map() -> dict:
    return common.load_json(_strategy_map_path(), {})


def _save_strategy_map(m: dict) -> None:
    common.save_json(_strategy_map_path(), m)


def _stats_by_key(led: dict, smap: dict) -> dict:
    """Per-'TICKER:strategy' realized stats from the sim ledger (shown in prompts,
    same role as state/portfolio.json stats in the live system)."""
    out: dict = {}
    for p in led.get("closed", []):
        key = f"{p['ticker']}:{smap.get(p['id'], 'unknown')}"
        s = out.setdefault(key, {"trades": 0, "wins": 0, "pnl": 0.0})
        s["trades"] += 1
        s["wins"] += 1 if p["pnl"] > 0 else 0
        s["pnl"] = round(s["pnl"] + p["pnl"], 2)
    return out


def _open_positions_for(led: dict, smap: dict, ticker: str) -> list[dict]:
    return [dict(p, strategy=smap.get(p["id"], "unknown"))
            for p in led["positions"] if p["ticker"] == ticker]


def _trim_chain(chain: dict, spot: float) -> list[dict]:
    contracts = [c for c in (chain or {}).get("contracts", []) if c.get("mid")]
    strikes = sorted({c["strike"] for c in contracts}, key=lambda k: abs(k - spot))
    keep = set(strikes[:PROMPT_CHAIN_STRIKES])
    return sorted((c for c in contracts if c["strike"] in keep),
                  key=lambda c: (c["type"], c["strike"]))


def _fmt_contract(c: dict) -> str:
    return (f"{c['occ']}  {c['type']:<4} K={c['strike']:<8} bid={c['bid']:<7} "
            f"ask={c['ask']:<7} mid={c['mid']:<7} iv={c.get('iv')} "
            f"delta={c.get('delta')}")


def _ticker_block(snapshot: dict, ticker: str, led: dict, smap: dict,
                  stats: dict) -> str:
    t = snapshot["tickers"][ticker]
    lines = [f"### {ticker}",
             f"price {t['price']}  change {t['change_pct']}%  VIXY {snapshot.get('vixy')}"]
    lines.append("daily bars: " + json.dumps(t.get("daily_bars", [])))
    lines.append("last intraday 5-min bars: " +
                 json.dumps((t.get("intraday_bars") or [])[-8:]))
    for cname in STRATEGIES_FOR(ticker):
        chain = (t.get("chains") or {}).get(cname)
        if not chain:
            lines.append(f"{cname} chain: N/A")
            continue
        lines.append(f"{cname} chain (exp {chain['expiration']}, {chain['dte']} DTE):")
        for c in _trim_chain(chain, t["price"]):
            lines.append("  " + _fmt_contract(c))
    news = [n["headline"] for n in (t.get("news") or [])[:8]]
    lines.append("news: " + (json.dumps(news) if news else "none"))
    pos = _open_positions_for(led, smap, ticker)
    lines.append("your open positions: " + (json.dumps([
        {"strategy": p["strategy"], "occ": p["occ"], "qty": p["qty"],
         "entry": p["entry_price"], "mark": p["mark"],
         "pnl_pct": round((p["mark"] - p["entry_price"]) / p["entry_price"] * 100, 1)
         if p["entry_price"] else 0}
        for p in pos]) if pos else "none"))
    keys = [f"{ticker}:{s}" for s in STRATEGIES_FOR(ticker)]
    track = {k: stats[k] for k in keys if k in stats}
    lines.append("your track record: " + (json.dumps(track) if track else "no closed trades yet"))
    return "\n".join(lines)


def _header(session: str, date_str: str, tickers: list[str]) -> str:
    close_note = ("This is the CLOSE session: lean toward exits; new entries need "
                  f"confidence >= {CLOSE_SESSION_NEW_ENTRY_CONF}.\n" if session == "close" else "")
    return f"""You are the decision engine of a semi-automated options trading system
(three strategies per symbol: short 1-3 DTE / medium 4-14 DTE / long 15-45 DTE).
Today is {date_str}, the {session} session. Decide independently for each
ticker x strategy below: {', '.join(tickers)}.
{close_note}
Rules:
- Actions: buy_call | buy_put | sell_to_close | hold.
- Only pick OCC symbols that appear in that ticker's chain shown below.
- sell_to_close only for positions listed under "your open positions".
- Confidence gates (enforced in code): short >= {CONF_THRESHOLDS['short']}, medium >= {CONF_THRESHOLDS['medium']}, long >= {CONF_THRESHOLDS['long']}.
- hold is always acceptable and is correct when nothing is clearly strong.

Answer with ONE JSON object and nothing else, keyed "TICKER:strategy" (every
ticker x strategy listed here must appear):
{{"SPY:medium": {{"action": "hold", "occ": null, "qty": 0, "confidence": 0.0,
"reasoning": "<one line>"}}, ...}}
"""


def cmd_build(snapshot_path: str) -> int:
    snapshot = common.load_snapshot(snapshot_path)
    date_str, session = snapshot["date"], snapshot["session"]
    if common.has_decision(ARM, date_str, session):
        print(f"arm0 already decided {date_str} {session} — nothing to do")
        return 0

    led = ledger_mod.load(ARM)
    smap = _load_strategy_map()
    stats = _stats_by_key(led, smap)
    groups = (bt_common.ARM0_OPEN_GROUPS if session == "open"
              else [bt_common.ARM0_UNIVERSE])

    pdir = common.prompts_dir(ARM)
    written = []
    for gi, group in enumerate(groups):
        present = [t for t in group if t in snapshot.get("tickers", {})]
        if not present:
            continue
        name = f"{date_str}_{session}_group{chr(65 + gi)}"
        body = [_header(session, date_str, present)]
        for t in present:
            body.append(_ticker_block(snapshot, t, led, smap, stats))
        path = os.path.join(pdir, f"{name}_prompt.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n\n".join(body))
        written.append(path)
        print(f"wrote {path} ({len(present)} tickers)")
    print("answer each prompt with an ISOLATED subagent; response path = "
          "prompt path with _prompt.md -> _response.json")
    common.log_run("sim_arm0.py", ["--build", date_str, session], True,
                   f"{len(written)} prompts")
    return 0


def _find_contract(snapshot: dict, ticker: str, strategy: str, occ: str):
    chain = (snapshot["tickers"].get(ticker, {}).get("chains") or {}).get(strategy)
    for c in (chain or {}).get("contracts", []):
        if c["occ"] == occ:
            return c
    return None


def _apply_one(led, smap, snapshot, key: str, dec: dict, session: str) -> tuple[str, str]:
    """Returns (action_taken, note)."""
    date_str = snapshot["date"]
    try:
        ticker, strategy = key.split(":")
    except ValueError:
        return "error", f"bad key {key!r}"
    if ticker not in snapshot.get("tickers", {}) or strategy not in STRATEGIES_FOR(ticker):
        return "error", f"unknown ticker/strategy {key!r}"

    action = (dec.get("action") or "hold").lower()
    conf = float(dec.get("confidence") or 0.0)
    occ = dec.get("occ")

    if action == "hold":
        return "hold", ""

    if action == "sell_to_close":
        pos = next((p for p in led["positions"]
                    if p["occ"] == occ and p["ticker"] == ticker
                    and smap.get(p["id"]) == strategy), None)
        if pos is None:
            return "blocked", f"{occ} not an open {key} position"
        c = _find_contract(snapshot, ticker, strategy, occ)
        fill = (fills.fill_price(c, "sell") if c and c.get("mid")
                else fills.fill_price({"bid": pos["mark"] * 0.98,
                                       "ask": pos["mark"] * 1.02,
                                       "mid": pos["mark"]}, "sell"))
        closed = ledger_mod.close_position(led, pos["id"], fill, date_str, "decision")
        return ("closed", f"{occ} @ {fill} pnl ${closed['pnl']:+.0f}") if closed \
            else ("error", "close failed")

    if action in ("buy_call", "buy_put"):
        direction = "call" if action == "buy_call" else "put"
        gate = (max(CONF_THRESHOLDS[strategy], CLOSE_SESSION_NEW_ENTRY_CONF)
                if session == "close" else CONF_THRESHOLDS[strategy])
        if conf < gate:
            return "blocked", f"confidence {conf:.2f} < {gate:.2f}"
        strat_open = [p for p in led["positions"]
                      if p["ticker"] == ticker and smap.get(p["id"]) == strategy]
        if len(strat_open) >= MAX_PER_STRATEGY[strategy]:
            return "blocked", f"{key} at max {MAX_PER_STRATEGY[strategy]} positions"
        if any(p["type"] == direction for p in strat_open):
            return "blocked", f"already long a {direction} in {key}"
        c = _find_contract(snapshot, ticker, strategy, occ)
        if c is None:
            return "blocked", f"{occ} not in the {key} chain"
        ok, why = fills.is_tradeable(c)
        if not ok:
            return "blocked", f"untradeable: {why}"
        qty = common.standard_qty(c["mid"])
        if qty < 1:
            return "blocked", "standard_qty=0 (too expensive)"
        fill = fills.fill_price(c, "buy")
        pos = ledger_mod.open_position(led, c, qty, fill, date_str,
                                       f"{date_str}_{session}_{key}.json")
        if pos is None:
            return "blocked", "ledger refused (cap/cash)"
        smap[pos["id"]] = strategy
        return "opened", f"{occ} x{qty} @ {fill}"

    return "error", f"unknown action {action!r}"


def cmd_apply(snapshot_path: str) -> int:
    snapshot = common.load_snapshot(snapshot_path)
    date_str, session = snapshot["date"], snapshot["session"]
    if common.has_decision(ARM, date_str, session):
        print(f"arm0 already decided {date_str} {session} — nothing to do")
        return 0

    # arm0's own cap replaces the league 2-cap (documented deviation)
    ledger_mod.MAX_OPEN_POSITIONS = ARM0_MAX_OPEN

    pdir = common.prompts_dir(ARM)
    prefix = f"{date_str}_{session}_group"
    responses = sorted(f for f in os.listdir(pdir)
                       if f.startswith(prefix) and f.endswith("_response.json"))
    prompts = sorted(f for f in os.listdir(pdir)
                     if f.startswith(prefix) and f.endswith("_prompt.md"))
    if not prompts:
        print(f"no arm0 prompts for {date_str} {session} — run --build first")
        return 0
    if len(responses) < len(prompts):
        print(f"waiting: {len(responses)}/{len(prompts)} responses present — nothing to do")
        return 0

    led = ledger_mod.load(ARM)
    smap = _load_strategy_map()
    n_err = 0
    for fn in responses:
        with open(os.path.join(pdir, fn), "r", encoding="utf-8") as f:
            raw = f.read()
        try:
            decs = json.loads(common.strip_json_fences(raw))
            assert isinstance(decs, dict)
        except Exception as e:
            print(f"  {fn}: UNPARSEABLE ({type(e).__name__}: {e}) — skipped")
            n_err += 1
            continue
        for key, dec in sorted(decs.items()):
            if not isinstance(dec, dict):
                print(f"  {key}: not a dict — skipped")
                n_err += 1
                continue
            taken, note = _apply_one(led, smap, snapshot, key, dec, session)
            ticker = key.split(":")[0]
            strategy = key.split(":")[1] if ":" in key else "unknown"
            if taken != "error":
                common.write_decision(
                    ARM, date_str, session, ticker, MODEL,
                    action=(dec.get("action") or "hold"),
                    direction=("call" if dec.get("action") == "buy_call" else
                               "put" if dec.get("action") == "buy_put" else None),
                    occ=dec.get("occ"), qty=dec.get("qty"),
                    rationale=(dec.get("reasoning") or "")[:400],
                    meta={"strategy": strategy, "confidence": dec.get("confidence"),
                          "applied": taken, "note": note, "sim": True},
                    suffix=strategy)
            flag = "" if taken in ("hold",) else f" [{taken}] {note}"
            print(f"  {key:<16} {dec.get('action', 'hold'):<14}{flag}")
            if taken == "error":
                n_err += 1

    ledger_mod.save(ARM, led)
    _save_strategy_map(smap)
    common.log_run("sim_arm0.py", ["--apply", date_str, session], n_err == 0,
                   f"errors={n_err}")
    return 0


def cmd_auto_hold(snapshot_path: str) -> int:
    """--no-llm dry runs: write hold decisions for every ticker x strategy."""
    snapshot = common.load_snapshot(snapshot_path)
    date_str, session = snapshot["date"], snapshot["session"]
    if common.has_decision(ARM, date_str, session):
        print(f"arm0 already decided {date_str} {session} — nothing to do")
        return 0
    n = 0
    for ticker in bt_common.ARM0_UNIVERSE:
        if ticker not in snapshot.get("tickers", {}):
            continue
        for strategy in STRATEGIES_FOR(ticker):
            common.write_decision(ARM, date_str, session, ticker, "none",
                                  action="hold", rationale="no-llm dry run",
                                  meta={"strategy": strategy, "sim": True},
                                  suffix=strategy)
            n += 1
    print(f"auto-hold: {n} decisions written")
    common.log_run("sim_arm0.py", ["--auto-hold", date_str, session], True, str(n))
    return 0


def main() -> int:
    _require_sim()
    ap = argparse.ArgumentParser(description="Arm 0 sim adapter (batched mode)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--auto-hold", action="store_true")
    ap.add_argument("--snapshot", default=None, help="default: newest in sim tree")
    args = ap.parse_args()

    snapshot_path = args.snapshot or common.newest_snapshot()
    if not snapshot_path or not os.path.exists(snapshot_path):
        print("no snapshot found — nothing to do")
        return 0
    if args.build:
        return cmd_build(snapshot_path)
    if args.apply:
        return cmd_apply(snapshot_path)
    return cmd_auto_hold(snapshot_path)


if __name__ == "__main__":
    sys.exit(main())
