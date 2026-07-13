"""Unattended supervisor for the scored-window grind across Codex quota windows.

sim_grind.py stops cleanly when Codex reports a usage limit ("try again at H:MM PM").
GPT-5.5's account cap only buys ~16 sim days per window, so finishing the 62-day
window needs several waits. This supervisor loops: resume the grind; if it stops on a
quota limit, parse the reset time from the output, sleep until then (+buffer), and
resume. Any non-quota failure exits non-zero for a human/Claude to inspect — a real
bug must never be silently retried.

Fully resumable and idempotent (delegates to sim_grind, which skips done days and
STOPS on failure). Launch once in the background:

  python experiments/sim_supervise.py --run run2 --start 2026-04-01 --end 2026-06-30 --workers 4
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse
import re
import subprocess
import time
from datetime import datetime, timedelta

PROGRESS_LOG = os.path.join(_HERE, "sim", "DAYLOOP_PROGRESS.md")
QUOTA_RE = re.compile(r"usage limit", re.I)
RESET_RE = re.compile(r"try again at\s+(\d{1,2}):(\d{2})\s*(AM|PM)", re.I)
MAX_CYCLES = 20            # generous ceiling; 62 days / ~16 per window ~ 4-5 cycles
RESET_BUFFER_S = 150       # wait a bit past the stated reset instant


def _log(line: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] SUPERVISOR: {line}", flush=True)
    with open(PROGRESS_LOG, "a", encoding="utf-8") as f:
        f.write(f"- {datetime.now():%Y-%m-%d %H:%M} SUPERVISOR: {line}\n")


def _seconds_until_reset(text: str) -> float | None:
    """Parse 'try again at 8:09 PM' -> seconds from now until that clock time today
    (or tomorrow if already past). Returns None if not found."""
    m = RESET_RE.search(text)
    if not m:
        return None
    hour, minute, ampm = int(m.group(1)), int(m.group(2)), m.group(3).upper()
    if ampm == "PM" and hour != 12:
        hour += 12
    elif ampm == "AM" and hour == 12:
        hour = 0
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def _run_grind(run_id, start, end, workers) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, os.path.join(_HERE, "sim_grind.py"),
         "--run", run_id, "--start", start, "--end", end, "--workers", str(workers)],
        cwd=_ROOT, capture_output=True, text=True)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def main() -> int:
    ap = argparse.ArgumentParser(description="Supervise the grind across Codex quota windows")
    ap.add_argument("--run", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    _log(f"start run={args.run} {args.start}..{args.end}")
    for cycle in range(1, MAX_CYCLES + 1):
        rc, out = _run_grind(args.run, args.start, args.end, args.workers)
        if rc == 0:
            _log(f"grind COMPLETE after {cycle} cycle(s)")
            return 0
        # non-zero: figure out whether it was the quota wall or a real bug
        if rc == 2 and QUOTA_RE.search(out):
            wait = _seconds_until_reset(out)
            if wait is None or wait < 0:
                wait = 3600.0  # couldn't parse a time; back off an hour
            wait += RESET_BUFFER_S
            resume_at = datetime.now() + timedelta(seconds=wait)
            _log(f"cycle {cycle}: Codex quota hit; sleeping {wait/60:.0f} min "
                 f"until ~{resume_at:%H:%M} then resuming")
            time.sleep(wait)
            continue
        # any other failure: stop and surface it
        _log(f"cycle {cycle}: NON-QUOTA failure (rc={rc}) — stopping for inspection.\n"
             f"tail:\n{out[-1500:]}")
        return 3
    _log(f"hit MAX_CYCLES={MAX_CYCLES} without completing — stopping")
    return 4


if __name__ == "__main__":
    sys.exit(main())
