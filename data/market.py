from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import pytz
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
from alpaca.data.enums import DataFeed

from config import Config

ET = pytz.timezone("America/New_York")


@dataclass
class MarketSnapshot:
    symbol: str
    price: float
    prev_close: float
    change_pct: float
    day_open: float
    day_high: float
    day_low: float
    volume: int
    avg_volume: float
    daily_bars: list[dict]    # last 5 trading days OHLCV
    intraday_bars: list[dict] # last 20 x 5-min bars
    vix_proxy: Optional[float]
    timestamp: str


def fetch_market_snapshot(cfg: Config, symbol: str = "SPY") -> MarketSnapshot:
    client = StockHistoricalDataClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)
    now_et = datetime.now(ET)

    # Daily bars — fetch 14 calendar days to guarantee 5+ trading days
    daily_req = StockBarsRequest(
        symbol_or_symbols=[symbol, "VIXY"],
        timeframe=TimeFrame.Day,
        start=(now_et - timedelta(days=14)).isoformat(),
        end=now_et.isoformat(),
        feed=DataFeed.IEX,
    )
    daily_data = client.get_stock_bars(daily_req)

    spy_bars = sorted(daily_data.data.get(symbol, []), key=lambda b: b.timestamp)
    vixy_bars = sorted(daily_data.data.get("VIXY", []), key=lambda b: b.timestamp)

    if not spy_bars:
        raise RuntimeError(f"No daily bars returned for {symbol}")

    latest = spy_bars[-1]
    prev = spy_bars[-2] if len(spy_bars) >= 2 else latest
    change_pct = ((latest.close - prev.close) / prev.close) * 100

    recent_5 = spy_bars[-5:]
    avg_vol = sum(b.volume for b in recent_5) / len(recent_5)

    # Intraday 5-min bars — look back 5 days to cover weekends/holidays
    intra_req = StockBarsRequest(
        symbol_or_symbols=symbol,
        timeframe=TimeFrame(5, TimeFrameUnit.Minute),
        start=(now_et - timedelta(days=5)).isoformat(),
        end=now_et.isoformat(),
        feed=DataFeed.IEX,
    )
    intraday_data = client.get_stock_bars(intra_req)
    intraday_bars = sorted(intraday_data.data.get(symbol, []), key=lambda b: b.timestamp)[-20:]

    vix_proxy = round(vixy_bars[-1].close, 2) if vixy_bars else None

    return MarketSnapshot(
        symbol=symbol,
        price=round(latest.close, 2),
        prev_close=round(prev.close, 2),
        change_pct=round(change_pct, 3),
        day_open=round(latest.open, 2),
        day_high=round(latest.high, 2),
        day_low=round(latest.low, 2),
        volume=latest.volume,
        avg_volume=round(avg_vol, 0),
        daily_bars=[
            {
                "date": b.timestamp.strftime("%Y-%m-%d"),
                "open": round(b.open, 2),
                "high": round(b.high, 2),
                "low": round(b.low, 2),
                "close": round(b.close, 2),
                "volume": b.volume,
            }
            for b in recent_5
        ],
        intraday_bars=[
            {
                "time": b.timestamp.astimezone(ET).strftime("%H:%M"),
                "open": round(b.open, 2),
                "high": round(b.high, 2),
                "low": round(b.low, 2),
                "close": round(b.close, 2),
                "volume": b.volume,
            }
            for b in intraday_bars
        ],
        vix_proxy=vix_proxy,
        timestamp=now_et.strftime("%Y-%m-%d %H:%M ET"),
    )
