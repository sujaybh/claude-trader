from config import Config
from alpaca.trading.client import TradingClient

cfg = Config.from_env()
client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)
positions = client.get_all_positions()
print(f"Total Alpaca positions: {len(positions)}")
for p in positions:
    print(f"  {p.symbol}  qty={p.qty}  side={p.side}  avg_entry={p.avg_entry_price}  unrealized_pl={p.unrealized_pl}")
