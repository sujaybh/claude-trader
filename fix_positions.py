"""Emergency cleanup:
1. Buy back the accidental SMH260612C00620000 short (qty=-1, -$720 P&L)
2. Remove phantom SPY260605P00758000 from local state
"""
import json
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import MarketOrderRequest
from alpaca.trading.enums import OrderSide, TimeInForce
from config import Config
from state.portfolio import PortfolioState, STATE_FILE

cfg = Config.from_env()
client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)

# 1. Close the accidental short position by buying to close
positions = client.get_all_positions()
print("Current Alpaca positions:")
for p in positions:
    print(f"  {p.symbol}  qty={p.qty}  side={p.side}  unrealized_pl={p.unrealized_pl}")

short_sym = "SMH260612C00620000"
short_pos = next((p for p in positions if p.symbol == short_sym), None)
if short_pos and float(short_pos.qty) < 0:
    buy_qty = abs(int(float(short_pos.qty)))
    print(f"\nClosing short {short_sym} by buying {buy_qty} contract(s) to close...")
    try:
        order = client.close_position(short_sym)
        print(f"close_position succeeded: {order.id} status={order.status}")
    except Exception as e:
        print(f"close_position failed: {e}")
        print("Trying submit_order buy...")
        try:
            req = MarketOrderRequest(
                symbol=short_sym,
                qty=buy_qty,
                side=OrderSide.BUY,
                time_in_force=TimeInForce.DAY,
            )
            order = client.submit_order(req)
            print(f"submit_order buy succeeded: {order.id} status={order.status}")
        except Exception as e2:
            print(f"submit_order buy also failed: {e2}")
else:
    print(f"\n{short_sym} not found as short or already closed.")

# 2. Remove phantom SPY260605P00758000 from local state
phantom_sym = "SPY260605P00758000"
state = PortfolioState.load(STATE_FILE)
before_count = len(state.positions)
state.positions = [p for p in state.positions if p.occ_symbol != phantom_sym]
after_count = len(state.positions)
if before_count != after_count:
    state.save(STATE_FILE)
    print(f"\nRemoved phantom {phantom_sym} from local state ({before_count} -> {after_count} positions)")
else:
    print(f"\n{phantom_sym} not found in local state (already removed)")

print("\nFinal local state positions:")
for p in state.positions:
    print(f"  [{p.symbol}/{p.strategy}] {p.occ_symbol}  qty={p.quantity}  entry=${p.entry_price}")
