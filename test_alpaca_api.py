"""
Live Alpaca API connectivity tests.
Requires valid ALPACA_API_KEY and ALPACA_SECRET_KEY in .env.
All tests hit the real (paper) Alpaca endpoints.
"""
from __future__ import annotations
import sys
import unittest
from datetime import datetime, timedelta

import pytz
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import AssetClass
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
from alpaca.data.enums import DataFeed

from config import Config

ET = pytz.timezone("America/New_York")
_cfg = Config.from_env()
_trading = TradingClient(_cfg.alpaca_api_key, _cfg.alpaca_secret_key, paper=_cfg.paper_trading)
_data = StockHistoricalDataClient(_cfg.alpaca_api_key, _cfg.alpaca_secret_key)


class TestAccountConnectivity(unittest.TestCase):
    def test_get_account(self):
        acct = _trading.get_account()
        self.assertIsNotNone(acct.id, "Account ID should not be None")
        self.assertIsNotNone(acct.status, "Account status should not be None")
        print(f"\n  account_id   : {acct.id}")
        print(f"  status       : {acct.status}")
        print(f"  portfolio_val: ${float(acct.portfolio_value):,.2f}")
        print(f"  buying_power : ${float(acct.buying_power):,.2f}")
        print(f"  cash         : ${float(acct.cash):,.2f}")
        print(f"  paper        : {_cfg.paper_trading}")

    def test_account_not_blocked(self):
        acct = _trading.get_account()
        self.assertNotEqual(str(acct.status), "ACCOUNT_BLOCKED", "Account is blocked")
        self.assertNotEqual(str(acct.status), "DISABLED", "Account is disabled")


class TestPositions(unittest.TestCase):
    def test_get_all_positions(self):
        positions = _trading.get_all_positions()
        self.assertIsInstance(positions, list)
        print(f"\n  total positions: {len(positions)}")
        for p in positions:
            print(f"    {p.symbol:30s}  qty={p.qty:>8}  market_val=${float(p.market_value):>10,.2f}  unrealized_pl=${float(p.unrealized_pl):>8,.2f}")

    def test_get_options_positions(self):
        all_pos = _trading.get_all_positions()
        options = [p for p in all_pos if p.asset_class == AssetClass.US_OPTION]
        equities = [p for p in all_pos if p.asset_class == AssetClass.US_EQUITY]
        print(f"\n  options positions : {len(options)}")
        print(f"  equity positions  : {len(equities)}")
        for p in options:
            cost = float(p.cost_basis) if p.cost_basis else 0.0
            mval = float(p.market_value)
            pl   = float(p.unrealized_pl)
            print(f"    {p.symbol:40s}  qty={p.qty}  cost=${cost:,.2f}  mval=${mval:,.2f}  P&L=${pl:,.2f}")
        self.assertIsInstance(options, list)


class TestOrders(unittest.TestCase):
    def test_get_recent_orders(self):
        from alpaca.trading.requests import GetOrdersRequest
        from alpaca.trading.enums import QueryOrderStatus
        req = GetOrdersRequest(status=QueryOrderStatus.ALL, limit=10)
        orders = _trading.get_orders(filter=req)
        self.assertIsInstance(orders, list)
        print(f"\n  recent orders (last 10): {len(orders)}")
        for o in orders:
            print(f"    {str(o.created_at)[:19]}  {o.symbol:30s}  {o.side.value:4s}  qty={o.qty}  status={o.status.value}")


class TestMarketData(unittest.TestCase):
    def test_spy_daily_bars(self):
        now = datetime.now(ET)
        # Use a list to get a multi-symbol BarSet (same pattern as market.py)
        req = StockBarsRequest(
            symbol_or_symbols=["SPY", "VIXY"],
            timeframe=TimeFrame.Day,
            start=(now - timedelta(days=30)).isoformat(),
            end=now.isoformat(),
            feed=DataFeed.IEX,
        )
        bar_set = _data.get_stock_bars(req)
        bars = sorted(bar_set.data.get("SPY", []), key=lambda b: b.timestamp)
        self.assertGreater(len(bars), 0, "Should have at least one SPY bar")
        latest = bars[-1]
        print(f"\n  SPY latest bar: date={latest.timestamp.date()}  close=${latest.close:.2f}  volume={latest.volume:,}")

    def test_vixy_bars(self):
        now = datetime.now(ET)
        req = StockBarsRequest(
            symbol_or_symbols=["SPY", "VIXY"],
            timeframe=TimeFrame.Day,
            start=(now - timedelta(days=30)).isoformat(),
            end=now.isoformat(),
            feed=DataFeed.IEX,
        )
        bar_set = _data.get_stock_bars(req)
        bars = sorted(bar_set.data.get("VIXY", []), key=lambda b: b.timestamp)
        self.assertGreater(len(bars), 0, "Should have at least one VIXY bar")
        latest = bars[-1]
        vix_proxy = round(latest.close, 2)
        print(f"\n  VIXY (VIX proxy): {vix_proxy}  (MAX_VIX gate = {_cfg.max_vix})")
        blocked = vix_proxy > _cfg.max_vix
        print(f"  new entry blocked by VIX: {blocked}")


class TestApiKeyValidity(unittest.TestCase):
    def test_credentials_accepted(self):
        """Smoke test — if auth fails the TradingClient call will raise."""
        acct = _trading.get_account()
        self.assertIsNotNone(acct)
        print(f"\n  API key prefix: {_cfg.alpaca_api_key[:8]}...")
        print("  credentials: OK")


if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    # Run in logical order
    for cls in [
        TestApiKeyValidity,
        TestAccountConnectivity,
        TestPositions,
        TestOrders,
        TestMarketData,
    ]:
        suite.addTests(loader.loadTestsFromTestCase(cls))
    runner = unittest.TextTestRunner(verbosity=2, stream=sys.stdout)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
