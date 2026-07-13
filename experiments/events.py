"""Event calendar helpers — earnings/macro windows and IV-kink event detection.

Spec: experiments/design/01_FOUNDATION.md section 7.
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import common
from common import parse_date

IV_KINK_THRESHOLD = 0.10


def load_calendar() -> dict:
    return common.load_json(common.CALENDAR_FILE, {"earnings": {}, "macro": []})


def _relevant_events(ticker: str, calendar: dict):
    """Yield (date_str, name) for this ticker's earnings and all macro events."""
    earnings = (calendar.get("earnings") or {}).get(ticker)
    if earnings:
        yield earnings, f"{ticker} earnings"
    for ev in calendar.get("macro") or []:
        # Macro events are written with an "event" key by the live freezer but a
        # "label" key by backfill_calendar.py (which built the sim calendars).
        # Accept either so the detector fires regardless of which producer wrote it.
        name = ev.get("event") or ev.get("label")
        if ev.get("date") and name:
            yield ev["date"], name


def days_to_event(ticker: str, date: str, calendar: dict):
    """Smallest number of days to this ticker's earnings or any macro event.
    Returns (days, name) with days signed (negative = event already passed), picked by
    smallest absolute distance. None if no events are known."""
    d = parse_date(date)
    best = None
    for ev_date, name in _relevant_events(ticker, calendar):
        try:
            delta = (parse_date(ev_date) - d).days
        except ValueError:
            continue
        if best is None or abs(delta) < abs(best[0]):
            best = (delta, name)
    return best


def in_window(ticker: str, date: str, calendar: dict, pre: int = 5, post: int = 2) -> bool:
    """True if date is within [event - pre, event + post] of any relevant event."""
    d = parse_date(date)
    for ev_date, _name in _relevant_events(ticker, calendar):
        try:
            delta = (parse_date(ev_date) - d).days
        except ValueError:
            continue
        # delta = days until event; in window when -post <= -delta... event-pre <= d <= event+post
        if -post <= delta <= pre:
            return True
    return False


def iv_kink_alert(screen_row: dict) -> bool:
    """Automatic event detector when the calendar is missing a date."""
    kink = screen_row.get("iv_kink")
    return kink is not None and kink > IV_KINK_THRESHOLD


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="League event calendar helpers")
    ap.add_argument("--ticker", default="SPY")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (default: today ET)")
    args = ap.parse_args()
    from datetime import datetime
    date_str = args.date or datetime.now(common.ET).strftime("%Y-%m-%d")
    cal = load_calendar()
    print(f"calendar: {len(cal.get('earnings', {}))} earnings, {len(cal.get('macro', []))} macro events")
    print(f"days_to_event({args.ticker}, {date_str}) = {days_to_event(args.ticker, date_str, cal)}")
    print(f"in_window({args.ticker}, {date_str}) = {in_window(args.ticker, date_str, cal)}")
    common.log_run("events.py", sys.argv[1:], True, "cli check")
