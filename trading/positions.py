from __future__ import annotations
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import AssetClass


def get_options_positions(client: TradingClient) -> list:
    all_positions = client.get_all_positions()
    return [p for p in all_positions if p.asset_class == AssetClass.US_OPTION]
