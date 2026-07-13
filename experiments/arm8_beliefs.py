"""Arm 8 belief-ledger I/O, claim validation, and calibration helpers.

Spec: experiments/design/ARM8_SNIPERS_LEDGER.md. Shared by arm8_build_prompt,
arm8_apply, and arm8_settle.
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import re

import common

ARM = "arm8"
MAX_SETTLE_DAYS = 14
BELIEF_MAX_AGE_DAYS = 21
TRADE_GATE_PROB = 0.60
CALIBRATION_MIN_N = 5

# The constraint that makes settlement mechanical: a claim must be objectively
# checkable from a price snapshot on the settle date.
CLAIM_RE = re.compile(
    r"^([A-Z.]+) closes (above|below) ([0-9]+(?:\.[0-9]+)?) on or before (\d{4}-\d{2}-\d{2})",
    re.IGNORECASE)
FORBIDDEN_WORDS = ("probably", "roughly", "sentiment")

BUCKETS = [("0.5-0.6", 0.5, 0.6), ("0.6-0.7", 0.6, 0.7),
           ("0.7-0.8", 0.7, 0.8), ("0.8+", 0.8, 1.01)]


def beliefs_path() -> str:
    return os.path.join(common.arm_dir(ARM), "beliefs.json")


def load_beliefs() -> dict:
    return common.load_json(beliefs_path(),
                            {"beliefs": [],
                             "calibration": {"n_settled": 0, "brier_mean": None,
                                             "buckets": {}}})


def save_beliefs(data: dict) -> None:
    common.save_json(beliefs_path(), data)


def next_belief_ids(data: dict, count: int = 2) -> list[str]:
    used = {b["id"] for b in data["beliefs"]}
    ids, n = [], 1
    while len(ids) < count:
        cand = f"B-{n:04d}"
        if cand not in used:
            ids.append(cand)
        n += 1
    return ids


def validate_claim(claim: str) -> tuple[bool, str]:
    """(ok, reason). Enforced with a regex so settlement stays mechanical."""
    low = (claim or "").lower()
    for w in FORBIDDEN_WORDS:
        if w in low:
            return False, f"forbidden word '{w}'"
    if not CLAIM_RE.match(claim or ""):
        return False, "claim must match '<TICKER> closes (above|below) <number> on or before <date>'"
    return True, "ok"


def parse_claim(claim: str):
    """(ticker, 'above'|'below', threshold, date) or None."""
    m = CLAIM_RE.match(claim or "")
    if not m:
        return None
    return m.group(1).upper(), m.group(2).lower(), float(m.group(3)), m.group(4)


def bucket_name(prob: float) -> str | None:
    for name, lo, hi in BUCKETS:
        if lo <= prob < hi:
            return name
    return None


def calibrated_prob(raw_prob: float, calibration: dict) -> float:
    """Realized frequency of the raw prob's bucket, once the bucket has >= 5 settled
    beliefs; raw prob until then. This is the self-learning gate."""
    name = bucket_name(raw_prob)
    if name is None:
        return raw_prob
    b = (calibration.get("buckets") or {}).get(name)
    if b and b.get("n", 0) >= CALIBRATION_MIN_N and b.get("freq") is not None:
        return float(b["freq"])
    return raw_prob


def render_beliefs_block(data: dict) -> str:
    open_beliefs = [b for b in data["beliefs"] if b["status"] == "open"]
    lines = ["== OPEN BELIEFS =="]
    if not open_beliefs:
        lines.append("none")
    for b in open_beliefs:
        lines.append(f"{b['id']}: {b['claim']}  (prob {b['prob']})")
        lines.append(f"  anti: {b['anti_claim']}  (prob {b['anti_prob']})")
        lines.append(f"  falsifier: {b['falsifier']}  settles: {b['settles']}")
        for ev in (b.get("evidence") or [])[-2:]:
            lines.append(f"  evidence {ev['date']}: {ev['update']} - {ev['reason']}")
    cal = data.get("calibration") or {}
    lines.append("")
    lines.append("== CALIBRATION (your own settled-belief track record) ==")
    if not cal.get("n_settled"):
        lines.append("no settled beliefs yet")
    else:
        lines.append(f"settled: {cal['n_settled']}  mean Brier: {cal.get('brier_mean')}")
        for name, b in sorted((cal.get("buckets") or {}).items()):
            if name == "anti":
                lines.append(f"  anti-claims: n={b.get('n', 0)} mean Brier {b.get('brier_mean')}")
            else:
                lines.append(f"  stated {name}: n={b.get('n', 0)} realized freq {b.get('freq')}")
    return "\n".join(lines)
