"""Shared helpers for the league experiment scripts.

Every experiment script bootstraps sys.path (repo root + experiments dir) and then
imports this module. Keep this module dependency-free of Alpaca — it must work offline.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, date

import pytz

ET = pytz.timezone("America/New_York")

EXPERIMENTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(EXPERIMENTS_DIR)

# Backtest isolation (design/03_BACKTEST.md section 4): when LEAGUE_DATA_DIR is set,
# every mutable path (snapshots, arms, run log, calendar) lives under it instead of
# experiments/. Live behavior is unchanged when the env var is absent.
DATA_ROOT = os.environ.get("LEAGUE_DATA_DIR") or EXPERIMENTS_DIR
SNAPSHOTS_DIR = os.path.join(DATA_ROOT, "snapshots")
ARMS_DIR = os.path.join(DATA_ROOT, "arms")
RUN_LOG = os.path.join(DATA_ROOT, "run_log.jsonl")
CALENDAR_FILE = os.path.join(DATA_ROOT, "calendar.json")

# League-wide constants (00_OVERVIEW.md unifying rules)
STARTING_CASH = 100000.0
MAX_OPEN_POSITIONS = 2
MAX_POSITION_COST = 5000.0
STOP_LOSS_PCT = 0.30
TAKE_PROFIT_PCT = 0.40
MAX_QTY = 5
SIZING_TARGET = 2500.0

VIRTUAL_ARMS = ["arm1", "arm2", "arm7", "arm8", "arm9", "arm10"]
# In backtest mode arm0 trades a virtual book too (it can't reach the real Alpaca
# account in the past), so fast_clock/scoreboard must manage it like the others.
if os.environ.get("LEAGUE_DATA_DIR"):
    VIRTUAL_ARMS = ["arm0"] + VIRTUAL_ARMS
# Opt-in extra arms (e.g. candidate arm1b before it's a permanent league member):
# comma-separated in LEAGUE_EXTRA_ARMS so fast_clock/scoreboard manage them without
# editing this list. Deduped, order preserved.
for _extra in (os.environ.get("LEAGUE_EXTRA_ARMS") or "").split(","):
    _extra = _extra.strip()
    if _extra and _extra not in VIRTUAL_ARMS:
        VIRTUAL_ARMS.append(_extra)

_OCC_RE = re.compile(r"^([A-Z.]+)(\d{6})([CP])(\d{8})$")


def parse_occ_full(occ: str):
    """Returns (ticker, option_type, expiration YYYY-MM-DD, strike) or None."""
    m = _OCC_RE.match(occ or "")
    if not m:
        return None
    yy, mm, dd = m.group(2)[:2], m.group(2)[2:4], m.group(2)[4:]
    opt_type = "call" if m.group(3) == "C" else "put"
    return m.group(1), opt_type, f"20{yy}-{mm}-{dd}", int(m.group(4)) / 1000.0


def arm_dir(arm: str) -> str:
    d = os.path.join(ARMS_DIR, arm)
    os.makedirs(d, exist_ok=True)
    return d


def decisions_dir(arm: str) -> str:
    d = os.path.join(arm_dir(arm), "decisions")
    os.makedirs(d, exist_ok=True)
    return d


def prompts_dir(arm: str) -> str:
    d = os.path.join(arm_dir(arm), "prompts")
    os.makedirs(d, exist_ok=True)
    return d


def write_decision(arm: str, date_str: str, session: str, ticker: str, model: str,
                   action: str, direction=None, occ=None, qty=None, rationale="",
                   meta=None, suffix: str = "") -> str:
    """Write a decision file in the standard league schema. Returns the file path."""
    dec = {
        "arm": arm, "date": date_str, "session": session, "model": model,
        "ticker": ticker, "action": action, "direction": direction,
        "occ": occ, "qty": qty, "rationale": rationale, "meta": meta or {},
    }
    name = f"{date_str}_{session}_{ticker}{('_' + suffix) if suffix else ''}.json"
    path = os.path.join(decisions_dir(arm), name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dec, f, indent=2)
    return path


def has_decision(arm: str, date_str: str, session: str) -> bool:
    """True if this arm already wrote any decision for this date/session (idempotency)."""
    d = decisions_dir(arm)
    prefix = f"{date_str}_{session}_"
    return any(fn.startswith(prefix) for fn in os.listdir(d))


def newest_snapshot(session: str | None = None) -> str | None:
    """Path of the most recent snapshot JSON ({date}_{open|close}.json), or None."""
    if not os.path.isdir(SNAPSHOTS_DIR):
        return None
    pat = re.compile(r"^\d{4}-\d{2}-\d{2}_(open|close)\.json$")
    files = [f for f in os.listdir(SNAPSHOTS_DIR) if pat.match(f)]
    if session:
        files = [f for f in files if f.endswith(f"_{session}.json")]
    if not files:
        return None
    files.sort(key=lambda f: os.path.getmtime(os.path.join(SNAPSHOTS_DIR, f)))
    return os.path.join(SNAPSHOTS_DIR, files[-1])


def load_snapshot(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_json(path: str, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def log_run(script: str, args, ok: bool, note: str = "") -> None:
    """Append one line to experiments/run_log.jsonl (02_RUNBOOKS.md failure convention)."""
    entry = {
        "ts": datetime.now(ET).isoformat(),
        "script": script,
        "args": list(args) if args else [],
        "ok": bool(ok),
        "note": note,
    }
    with open(RUN_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def standard_qty(mid: float) -> int:
    """League sizing rule: qty = max(1, int(2500/(mid*100))), cost <= $5000, qty <= 5.
    Returns 0 if even 1 contract exceeds the cost cap."""
    if not mid or mid <= 0:
        return 0
    qty = max(1, int(SIZING_TARGET / (mid * 100)))
    qty = min(qty, MAX_QTY)
    while qty > 0 and mid * 100 * qty > MAX_POSITION_COST:
        qty -= 1
    return qty


def parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def strip_json_fences(text: str) -> str:
    """Strip markdown code fences models wrap around JSON, return the JSON body."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.DOTALL)
    if m:
        t = m.group(1).strip()
    # Fall back to the outermost braces if there is leading/trailing prose
    if not t.startswith("{"):
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            t = t[start:end + 1]
    return t
