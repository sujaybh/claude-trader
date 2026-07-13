from __future__ import annotations
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import AssetClass


def get_options_positions(client: TradingClient) -> list:
    all_positions = client.get_all_positions()
    return [p for p in all_positions if p.asset_class == AssetClass.US_OPTION]


def fetch_live_prices(client: TradingClient) -> dict:
    """Return {occ_symbol: (current_price, unrealized_pl, unrealized_plpc)} for all open options."""
    result = {}
    for p in get_options_positions(client):
        try:
            current = float(p.current_price or 0)
            unreal_pl = float(p.unrealized_pl or 0)
            unreal_plpc = float(p.unrealized_plpc or 0)
            result[p.symbol] = (current, unreal_pl, unreal_plpc)
        except (TypeError, ValueError):
            pass
    return result
