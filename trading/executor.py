from __future__ import annotations
import logging
from datetime import date, datetime
from typing import Optional

import pytz
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import (
    MarketOrderRequest,
    LimitOrderRequest,
    GetOptionContractsRequest,
)
from alpaca.trading.enums import OrderSide, TimeInForce, ContractType

from config import Config
from llm.prompts import TradeDecision

ET = pytz.timezone("America/New_York")

log = logging.getLogger(__name__)


def _find_contract(
    client: TradingClient,
    underlying: str,
    expiration: date,
    strike: float,
    option_type: ContractType,
) -> Optional[str]:
    """Return the OCC symbol for a matching active contract, or None."""
    req = GetOptionContractsRequest(
        underlying_symbols=[underlying],
        expiration_date=expiration,
        type=option_type,
        strike_price_gte=str(strike - 0.5),
        strike_price_lte=str(strike + 0.5),
        status="active",
        limit=10,
    )
    resp = client.get_option_contracts(req)
    contracts = resp.option_contracts if hasattr(resp, "option_contracts") else list(resp)
    active = [c for c in contracts if getattr(c, "tradable", True)]
    if not active:
        return None
    # Pick the closest strike
    best = min(active, key=lambda c: abs(float(c.strike_price) - strike))
    return best.symbol


def _client_order_id(strategy: str, action: str) -> str:
    ts = datetime.now(ET).strftime("%Y%m%d%H%M%S%f")
    return f"investor-{strategy}-{action}-{ts}"


def execute_decision(
    client: TradingClient,
    decision: TradeDecision,
    cfg: Config,
) -> Optional[object]:
    strategy = decision.strategy or "unknown"

    if decision.action == "hold":
        return None

    # ── Sell to close ──────────────────────────────────────────────────────
    if decision.action == "sell_to_close":
        if not decision.close_symbol:
            log.error("sell_to_close missing close_symbol")
            return None
        qty = None
        positions = client.get_all_positions()
        for p in positions:
            if p.symbol == decision.close_symbol:
                qty = int(float(p.qty))
                break
        if qty is None:
            log.warning(
                "sell_to_close: position %s not found in Alpaca live positions — skipping to avoid uncovered sell",
                decision.close_symbol,
            )
            return None
        log.info("Closing [%s] position via close_position: %s x%s", strategy, decision.close_symbol, qty)
        try:
            return client.close_position(decision.close_symbol)
        except Exception as e:
            log.error("close_position failed for %s: %s — falling back to submit_order", decision.close_symbol, e)
            order_req = MarketOrderRequest(
                symbol=decision.close_symbol,
                qty=qty,
                side=OrderSide.SELL,
                time_in_force=TimeInForce.DAY,
                client_order_id=_client_order_id(strategy, "sell"),
            )
            try:
                return client.submit_order(order_req)
            except Exception as e2:
                log.error("submit_order also failed for %s: %s — skipping", decision.close_symbol, e2)
                return None

    # ── Buy call or put ────────────────────────────────────────────────────
    if decision.expiration is None or decision.strike is None or decision.quantity is None:
        log.error("Buy action missing required fields: %s", decision)
        return None

    expiry = date.fromisoformat(decision.expiration)
    opt_type = ContractType.CALL if decision.action == "buy_call" else ContractType.PUT

    underlying = decision.underlying or "SPY"
    contract_symbol = _find_contract(client, underlying, expiry, decision.strike, opt_type)
    if contract_symbol is None:
        log.error(
            "No tradable contract found for %s %s %s @ %s",
            underlying, decision.action, expiry, decision.strike,
        )
        return None

    log.info(
        "Placing [%s] %s order: %s x%s  (limit=%s)",
        strategy, decision.action, contract_symbol, decision.quantity, decision.limit_price,
    )

    if decision.order_type == "limit" and decision.limit_price:
        order_req = LimitOrderRequest(
            symbol=contract_symbol,
            qty=decision.quantity,
            side=OrderSide.BUY,
            time_in_force=TimeInForce.DAY,
            limit_price=decision.limit_price,
            client_order_id=_client_order_id(strategy, "buy"),
        )
    else:
        order_req = MarketOrderRequest(
            symbol=contract_symbol,
            qty=decision.quantity,
            side=OrderSide.BUY,
            time_in_force=TimeInForce.DAY,
            client_order_id=_client_order_id(strategy, "buy"),
        )

    return client.submit_order(order_req)
