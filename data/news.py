from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import pytz
from alpaca.data.historical.news import NewsClient
from alpaca.data.requests import NewsRequest

from config import Config

ET = pytz.timezone("America/New_York")

# Symbols to pull news for by default: macro ETFs + semiconductor universe + S&P 500 weights
_NEWS_SYMBOLS = [
    # Macro / broad market
    "SPY", "QQQ", "IWM",
    # Semiconductor ETFs
    "SOXX", "SMH",
    # Semiconductor stocks
    "NVDA", "AMD", "AVGO", "TSM", "QCOM", "MU", "AMAT", "LRCX", "INTC",
    # Top S&P 500 weights
    "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA",
    "JPM", "V", "UNH",
]


@dataclass
class NewsItem:
    headline: str
    summary: str
    source: str
    published_at: str
    symbols: list[str]
    url: str


def fetch_news(cfg: Config, lookback_hours: int = 12, limit: int = 25, symbols: list[str] | None = None) -> list[NewsItem]:
    client = NewsClient(cfg.alpaca_api_key, cfg.alpaca_secret_key)
    now = datetime.now(ET)

    req = NewsRequest(
        symbols=",".join(symbols or _NEWS_SYMBOLS),  # alpaca-py expects comma-separated string
        start=(now - timedelta(hours=lookback_hours)).isoformat(),
        end=now.isoformat(),
        limit=limit,
        sort="desc",
        include_content=False,
    )

    result = client.get_news(req)
    items: list[NewsItem] = []

    for article in result.data.get("news", []):
        items.append(NewsItem(
            headline=article.headline or "",
            summary=(article.summary or "")[:300],
            source=article.author or "Unknown",
            published_at=(
                article.created_at.astimezone(ET).strftime("%H:%M ET")
                if article.created_at else ""
            ),
            symbols=article.symbols or [],
            url=article.url or "",
        ))

    return items
