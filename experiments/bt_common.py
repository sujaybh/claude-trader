"""Shared helpers for the backtest (Time Machine) scripts.

Spec: experiments/design/03_BACKTEST.md. Offline math only — no Alpaca imports here,
so the T-series unit tests never need network.
"""
from __future__ import annotations

import sys, os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import math
from datetime import date, timedelta

import pricing

R_RATE = 0.04          # the League's documented risk-free rate (03_BACKTEST.md deviation #1)
IV_LO, IV_HI = 1e-4, 5.0

SIM_DIR = os.path.join(_HERE, "sim")

# Arm 0 batched-mode groups (03_BACKTEST.md section 5.1) — the .env diet universe
ARM0_UNIVERSE = ["SPY", "NVDA", "AMD", "AVGO", "TSM", "MU", "SMH", "SOXX"]
ARM0_OPEN_GROUPS = [["SPY", "NVDA", "AMD", "AVGO"], ["TSM", "MU", "SMH", "SOXX"]]


# ── Black-Scholes: IV solve + greeks ──────────────────────────────────────────

def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def solve_iv(option_type: str, S: float, K: float, T_years: float, price: float,
             r: float = R_RATE):
    """Bisection-solve implied vol from an option price. Returns None when the price
    is at/below intrinsic, non-positive, or outside the [IV_LO, IV_HI] bracket."""
    if not price or price <= 0 or S <= 0 or K <= 0 or T_years <= 0:
        return None
    intrinsic = max(0.0, S - K) if option_type == "call" else max(0.0, K - S)
    if price <= intrinsic + 1e-6:
        return None
    lo, hi = IV_LO, IV_HI
    p_lo = pricing.bs_price(option_type, S, K, T_years, lo, r)
    p_hi = pricing.bs_price(option_type, S, K, T_years, hi, r)
    if not (p_lo <= price <= p_hi):
        return None
    for _ in range(80):
        mid_iv = 0.5 * (lo + hi)
        p = pricing.bs_price(option_type, S, K, T_years, mid_iv, r)
        if abs(p - price) < 1e-7:
            return round(mid_iv, 4)
        if p < price:
            lo = mid_iv
        else:
            hi = mid_iv
    return round(0.5 * (lo + hi), 4)


def bs_greeks(option_type: str, S: float, K: float, T_years: float, iv: float,
              r: float = R_RATE):
    """Returns dict(delta, gamma, theta, vega) — theta per calendar day, vega per
    1.0 vol point, matching typical chain-snapshot conventions. None values if
    inputs are degenerate."""
    if S <= 0 or K <= 0 or T_years <= 0 or not iv or iv <= 0:
        return {"delta": None, "gamma": None, "theta": None, "vega": None}
    sqT = math.sqrt(T_years)
    d1 = (math.log(S / K) + (r + 0.5 * iv * iv) * T_years) / (iv * sqT)
    d2 = d1 - iv * sqT
    pdf1 = _norm_pdf(d1)
    if option_type == "call":
        delta = pricing.norm_cdf(d1)
        theta_y = (-S * pdf1 * iv / (2 * sqT)
                   - r * K * math.exp(-r * T_years) * pricing.norm_cdf(d2))
    else:
        delta = pricing.norm_cdf(d1) - 1.0
        theta_y = (-S * pdf1 * iv / (2 * sqT)
                   + r * K * math.exp(-r * T_years) * pricing.norm_cdf(-d2))
    return {
        "delta": round(delta, 4),
        "gamma": round(pdf1 / (S * iv * sqT), 6),
        "theta": round(theta_y / 365.0, 4),
        "vega": round(S * pdf1 * sqT / 100.0, 4),
    }


# ── Contract-universe reconstruction helpers ─────────────────────────────────

_GRID_STEPS = (0.5, 1.0, 2.5, 5.0)


def strike_grid(price: float, radius_pct: float) -> list[float]:
    """Candidate strikes within +-radius: union of all plausible exchange steps.
    Over-generation is fine — the bars probe (V1 fallback) keeps only symbols that
    actually existed."""
    lo, hi = price * (1 - radius_pct), price * (1 + radius_pct)
    out = set()
    for step in _GRID_STEPS:
        k = math.floor(lo / step) * step
        while k <= hi + 1e-9:
            if k >= lo - 1e-9 and k > 0:
                out.add(round(k, 2))
            k += step
    return sorted(out)


def occ_symbol(ticker: str, expiry: date, option_type: str, strike: float) -> str:
    return (f"{ticker}{expiry.strftime('%y%m%d')}"
            f"{'C' if option_type == 'call' else 'P'}{int(round(strike * 1000)):08d}")


_EXPIRY_WEEKDAYS = {"mwf": {0, 2, 4}, "weekly": {4}, "monthly": {4}}

# US market holidays in the backtest window (2026). July 3 was a half-day; counting
# it as a full trading day is a documented approximation.
MARKET_HOLIDAYS_2026 = {
    date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
    date(2026, 5, 25), date(2026, 6, 19), date(2026, 9, 7),
    date(2026, 11, 26), date(2026, 12, 25),
}
HALF_DAYS_2026 = {date(2026, 7, 3), date(2026, 11, 27), date(2026, 12, 24)}
# Days with no option expirations despite the market trading (empirically verified
# against the contracts endpoint: zero 2026-07-03 contracts exist; that week's
# weeklies were listed for Thursday 2026-07-02).
NO_EXPIRY_DAYS_2026 = {date(2026, 7, 3)}


def trading_days_between(start: date, end: date) -> float:
    """Trading days in (start, end] — weekdays minus holidays, half-days count 0.5.
    Used for the derived-mid IV carry-forward so dead weekend/holiday time isn't
    double-decayed (03_BACKTEST.md section 3.2.3)."""
    if end <= start:
        return 0.0
    n, d = 0.0, start
    while d < end:
        d += timedelta(days=1)
        if d.weekday() < 5 and d not in MARKET_HOLIDAYS_2026:
            n += 0.5 if d in HALF_DAYS_2026 else 1.0
    return n


def trading_T(start: date, end: date) -> float:
    """Year-fraction in trading time (252-day year), floored above zero."""
    return max(trading_days_between(start, end), 0.25) / 252.0


def expiry_for_date(schedule: str, min_dte: int, max_dte: int, today: date) -> date:
    """data/options._next_expiry with `today` injected, plus holiday adjustment:
    when the scheduled expiry falls on a market holiday (Juneteenth Friday, July-3
    observed, Good Friday), exchanges list the contract on the prior business day —
    the live picker lacks this and fetched empty chains those weeks. T4 asserts
    parity on non-holiday expiries and the Thursday adjustment on holiday ones."""
    valid_days = _EXPIRY_WEEKDAYS.get(schedule, {4})
    candidate = None
    for offset in range(1, max_dte + 1):
        d = today + timedelta(days=offset)
        if offset >= min_dte and d.weekday() in valid_days:
            candidate = d
            break
    if candidate is None:
        candidate = today + timedelta(days=7)
    no_expiry = MARKET_HOLIDAYS_2026 | NO_EXPIRY_DAYS_2026
    while candidate in no_expiry and candidate > today + timedelta(days=1):
        candidate -= timedelta(days=1)
    return candidate


# ── Sim tree ─────────────────────────────────────────────────────────────────

def sim_run_dir(run_id: str) -> str:
    d = os.path.join(SIM_DIR, run_id)
    os.makedirs(d, exist_ok=True)
    return d


def sim_env(run_id: str) -> dict:
    """Environment for child processes so all League paths land in the sim tree."""
    env = dict(os.environ)
    env["LEAGUE_DATA_DIR"] = sim_run_dir(run_id)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env
