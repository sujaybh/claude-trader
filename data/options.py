from __future__ import annotations
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from alpaca.data.historical import OptionHistoricalDataClient
from alpaca.data.requests import OptionChainRequest

from config import Config


@dataclass
class OptionSnap:
    symbol: str        # OCC symbol
    strike: float
    option_type: str   # "call" or "put"
    expiration: str    # YYYY-MM-DD
    bid: float
    ask: float
    mid: float
    last: float
    iv: float
    delta: Optional[float]
    gamma: Optional[float]
    theta: Optional[float]
    vega: Optional[float]
    open_interest: Optional[int]


@dataclass
class OptionsContext:
    underlying: str
    underlying_price: float
    expiration: str
    dte: int
    atm_call: Optional[OptionSnap]
    atm_put: Optional[OptionSnap]
    nearby_calls: list[OptionSnap] = field(default_factory=list)
    nearby_puts: list[OptionSnap] = field(default_factory=list)


_OCC_RE = re.compile(r'^([A-Z.]+)(\d{6})([CP])(\d{8})$')


def _parse_occ(symbol: str) -> tuple[str, str, float] | None:
    """Returns (option_type, expiration YYYY-MM-DD, strike) or None."""
    m = _OCC_RE.match(symbol)
    if not m:
        return None
    date_str = m.group(2)               # YYMMDD
    type_char = m.group(3)
    strike = int(m.group(4)) / 1000.0
    yy, mm, dd = date_str[:2], date_str[2:4], date_str[4:]
    expiration = f"20{yy}-{mm}-{dd}"
    opt_type = "call" if type_char == "C" else "put"
    return opt_type, expiration, strike


_EXPIRY_WEEKDAYS: dict[str, set[int]] = {
    "mwf":     {0, 2, 4},  # Mon=0, Wed=2, Fri=4 — SPY, QQQ, broad ETFs
    "weekly":  {4},         # Fridays only — most individual stocks
    "monthly": {4},         # Fridays only — caller targets 3rd Friday via DTE range
}


def _next_expiry(schedule: str, min_dte: int, max_dte: int) -> date:
    """Return the nearest valid expiry date given an expiry schedule and DTE bounds."""
    today = date.today()
    valid_days = _EXPIRY_WEEKDAYS.get(schedule, {4})
    for offset in range(1, max_dte + 1):
        candidate = today + timedelta(days=offset)
        if offset >= min_dte and candidate.weekday() in valid_days:
            return candidate
    return today + timedelta(days=7)


def _next_spy_expiry(min_dte: int = 4, max_dte: int = 14) -> date:
    """Backward-compatible alias for SPY Mon/Wed/Fri schedule."""
    return _next_expiry("mwf", min_dte, max_dte)


def fetch_options_context(
    cfg: Config,
    underlying_price: float,
    underlying: str = "SPY",
    strike_radius_pct: float = 0.011,
    dte_min: int = 4,
    dte_max: int = 14,
    expiry_schedule: str = "mwf",
) -> OptionsContext:
    strike_radius = round(underlying_price * strike_radius_pct, 2)
    expiry = _next_expiry(expiry_schedule, min_dte=dte_min, max_dte=dte_max)
    dte = (expiry - date.today()).days

    client = OptionHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)

    req = OptionChainRequest(
        underlying_symbol=underlying,
        expiration_date=expiry,
        strike_price_gte=underlying_price - strike_radius,
        strike_price_lte=underlying_price + strike_radius,
    )
    chain: dict = client.get_option_chain(req)

    calls: list[OptionSnap] = []
    puts: list[OptionSnap] = []

    for occ_symbol, snap in chain.items():
        parsed = _parse_occ(occ_symbol)
        if parsed is None:
            continue
        opt_type, expiration, strike = parsed

        quote = snap.latest_quote
        trade = snap.latest_trade
        greeks = snap.greeks

        bid = float(quote.bid_price or 0) if quote else 0.0
        ask = float(quote.ask_price or 0) if quote else 0.0
        mid = round((bid + ask) / 2, 2) if (bid or ask) else 0.0
        last = float(trade.price) if trade and trade.price else mid
        iv = round(float(snap.implied_volatility or 0), 4)

        item = OptionSnap(
            symbol=occ_symbol,
            strike=strike,
            option_type=opt_type,
            expiration=expiration,
            bid=bid,
            ask=ask,
            mid=mid,
            last=last,
            iv=iv,
            delta=round(float(greeks.delta), 4) if greeks and greeks.delta is not None else None,
            gamma=round(float(greeks.gamma), 6) if greeks and greeks.gamma is not None else None,
            theta=round(float(greeks.theta), 4) if greeks and greeks.theta is not None else None,
            vega=round(float(greeks.vega), 4) if greeks and greeks.vega is not None else None,
            open_interest=None,  # not available in alpaca-py OptionsSnapshot
        )

        if opt_type == "call":
            calls.append(item)
        else:
            puts.append(item)

    calls.sort(key=lambda x: x.strike)
    puts.sort(key=lambda x: x.strike)

    def _atm(options: list[OptionSnap]) -> Optional[OptionSnap]:
        if not options:
            return None
        return min(options, key=lambda x: abs(x.strike - underlying_price))

    return OptionsContext(
        underlying=underlying,
        underlying_price=underlying_price,
        expiration=str(expiry),
        dte=dte,
        atm_call=_atm(calls),
        atm_put=_atm(puts),
        nearby_calls=calls,
        nearby_puts=puts,
    )
