"""Step 3 (midday): Execute exit-only decisions from the midday monitoring check.

Identical to step3.py but SESSION is hardcoded to 'midday' and DECISIONS should
only ever contain sell_to_close entries. No new positions are opened at midday.

Usage:
    python step3_midday.py
"""
import os
import json
import pytz
from datetime import datetime

SESSION = 'midday'

ET = pytz.timezone('America/New_York')

# ── PASTE sell_to_close DECISIONS FROM MIDDAY REVIEW HERE ────────────────────
# Midday check 2026-07-07 ~12:40 ET.
# SOXX/medium put (SOXX260717P00535000, entry $22.50) down -34.7%: SOXX bounced
# intraday from the session low ($536.34 -> ~$550-554) after the put was bought
# near that low; the medium-strategy day-2-rout thesis isn't broken (SOXX still
# -5.4% on the day vs prior close) but the drawdown breaches both the midday
# >30% exit rule and the >25% same-day-open override. Exiting now rather than
# risking further decay into the close.
# MU/medium put -11.7% and the reconciled SPY/unknown call (actually the
# 2026-07-01 SPY/long position, entry ~$8.60, currently -13.1%) both remain
# well within hold range -- no action.
DECISIONS = {
    'SOXX/medium': {
        'action': 'sell_to_close',
        'expiration': None, 'strike': None, 'quantity': None,
        'order_type': 'market', 'limit_price': None,
        'close_symbol': 'SOXX260717P00535000',
        'reasoning': 'Down 34.7% intraday: SOXX bounced off the session low after entry, crushing the put despite the day-2 sector rout thesis still holding (SOXX -5.4% vs prior close). Breaches midday >30% and same-day >25% exit thresholds. Exiting before further decay into close.',
        'confidence': 0.85, 'market_outlook': 'neutral',
    },
}
# ─────────────────────────────────────────────────────────────────────────────

_HOLD = {
    'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None,
    'order_type': None, 'limit_price': None, 'close_symbol': None,
    'reasoning': 'no decision provided', 'confidence': 0.0, 'market_outlook': 'neutral',
}

from config import Config
from data.market import fetch_market_snapshot
from data.news import fetch_news
from data.options import fetch_options_context
from llm.prompts import TradeDecision
from strategies.config import STRATEGIES
from state.portfolio import PortfolioState, STATE_FILE, DecisionRecord, PositionRecord
from trading.risk import RiskChecker
from trading.executor import execute_decision
from trading.positions import fetch_live_prices
from journal.logger import JournalLogger
from alpaca.trading.client import TradingClient
from state.portfolio import reconcile_state
from universe.config import UNIVERSE

cfg = Config.from_env()
risk = RiskChecker(cfg)
journal = JournalLogger()
print(f'Journal: {journal.path}')
trading_client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)
state = PortfolioState.load(STATE_FILE)

# Sync state against Alpaca before any decisions -- kills phantom positions
reconcile_state(state, trading_client, journal)
state.save(STATE_FILE)

# Fetch live prices for all open options positions
live_prices = fetch_live_prices(trading_client)

# Build forced stop-loss sells: any position down > 30% gets closed regardless of LLM decision
_STOP_LOSS_PCT = -0.30
FORCED_SELLS = {}
_unknown_stop_losses = []  # positions with strategy="unknown" need direct execution, not DECISIONS routing
for pos in state.positions:
    if pos.occ_symbol in live_prices:
        _cur, _pl, _plpc = live_prices[pos.occ_symbol]
        if _plpc < _STOP_LOSS_PCT:
            print(f'  STOP-LOSS TRIGGERED: {pos.occ_symbol}  unrealized={_plpc:+.1%}  forcing sell_to_close')
            if pos.strategy == 'unknown':
                _unknown_stop_losses.append(pos)
            else:
                key = f'{pos.symbol}/{pos.strategy}'
                FORCED_SELLS[key] = {
                    'action': 'sell_to_close', 'expiration': None, 'strike': None, 'quantity': None,
                    'order_type': None, 'limit_price': None, 'close_symbol': pos.occ_symbol,
                    'reasoning': f'STOP-LOSS: unrealized {_plpc:+.1%} < {_STOP_LOSS_PCT:.0%} threshold. Auto-exit.',
                    'confidence': 1.0, 'market_outlook': 'neutral',
                }

# Execute stop-losses for unknown-strategy positions immediately
for pos in _unknown_stop_losses:
    _dec = TradeDecision(
        action='sell_to_close', close_symbol=pos.occ_symbol,
        reasoning=f'STOP-LOSS: unknown-strategy position, forced exit.',
        confidence=1.0, market_outlook='neutral',
    )
    _dec.strategy = 'unknown'
    _dec.underlying = pos.symbol
    _order = execute_decision(trading_client, _dec, cfg)
    if _order:
        print(f'  UNKNOWN STOP-LOSS ORDER: {_order.symbol}  qty={_order.qty}  status={_order.status}')
        journal.log_event('order_placed', {
            'symbol': pos.symbol, 'strategy': 'unknown',
            'order_id': str(_order.id), 'contract': _order.symbol,
            'qty': str(_order.qty), 'side': str(_order.side), 'status': str(_order.status),
            'note': 'stop-loss forced exit (unknown strategy)',
        })
        fill_price = float(_order.filled_avg_price) if getattr(_order, 'filled_avg_price', None) else None
        if fill_price and pos.entry_price:
            _pnl = (fill_price - pos.entry_price) * pos.quantity * 100
            state.close_position(pos.occ_symbol, pnl=_pnl, outcome='loss' if _pnl < 0 else 'profit')
        else:
            state.close_position(pos.occ_symbol, outcome='sold')
        state.save(STATE_FILE)

active = [s for s in UNIVERSE if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)]

all_news_tickers = {'SPY', 'QQQ'}
for s in active:
    all_news_tickers.add(s.ticker)
    all_news_tickers.update(s.sector_etfs)
    all_news_tickers.update(s.peers)
all_news = fetch_news(cfg, symbols=sorted(all_news_tickers), limit=50)

for symbol_cfg in active:
    ticker = symbol_cfg.ticker
    market = fetch_market_snapshot(cfg, symbol=ticker)
    relevant = {ticker} | set(symbol_cfg.sector_etfs) | set(symbol_cfg.peers) | {'SPY', 'QQQ'}
    news = [n for n in all_news if not n.symbols or any(s in relevant for s in n.symbols)]

    for strategy in STRATEGIES:
        if strategy.name in symbol_cfg.skip_strategies:
            continue

        key = f'{ticker}/{strategy.name}'

        # Forced stop-loss overrides LLM decision; otherwise use DECISIONS or hold
        raw = FORCED_SELLS.get(key) or DECISIONS.get(key, _HOLD)
        if raw is _HOLD and key not in DECISIONS and key not in FORCED_SELLS:
            # Midday is exit-only -- skip strategy blocks with no exit decision entirely
            continue

        print(f'-- [{ticker}/{strategy.name.upper()}] --')
        strategy_positions = state.get_positions(ticker, strategy.name)

        decision = TradeDecision(**raw)
        decision.strategy = strategy.name
        decision.underlying = ticker
        print(f'  {decision.action.upper()}  conf={decision.confidence:.2f}  {decision.market_outlook}')
        print(f'  {decision.reasoning[:120]}')

        risk_result = risk.check(decision, market, strategy_positions, strategy, portfolio_state=state)
        journal.log_event('llm_decision', {**raw, 'symbol': ticker, 'strategy': strategy.name})
        journal.log_event('risk_check', {**risk_result, 'symbol': ticker, 'strategy': strategy.name})
        now_iso = datetime.now(ET).isoformat()

        if not risk_result['passed']:
            print(f'  RISK BLOCKED: {risk_result["reason"]}')
            state.add_decision(ticker, strategy.name, DecisionRecord(
                ts=now_iso, session=SESSION, symbol=ticker, strategy=strategy.name,
                action=decision.action, reasoning=decision.reasoning,
                confidence=decision.confidence, market_outlook=decision.market_outlook,
            ))
            state.save(STATE_FILE)
            print()
            continue

        order = execute_decision(trading_client, decision, cfg)
        if order:
            print(f'  ORDER PLACED: id={order.id}  symbol={order.symbol}  qty={order.qty}  status={order.status}')
            journal.log_event('order_placed', {
                'symbol': ticker, 'strategy': strategy.name,
                'order_id': str(order.id), 'contract': order.symbol,
                'qty': str(order.qty), 'side': str(order.side), 'status': str(order.status),
            })
            if decision.action == 'sell_to_close' and decision.close_symbol:
                fill_price = float(order.filled_avg_price) if getattr(order, 'filled_avg_price', None) else None
                pos_rec = next((p for p in state.positions if p.occ_symbol == decision.close_symbol), None)
                if fill_price and pos_rec and pos_rec.entry_price:
                    realized_pnl = (fill_price - pos_rec.entry_price) * pos_rec.quantity * 100
                    outcome = 'profit' if realized_pnl > 0 else 'loss'
                    print(f'  REALIZED P&L: fill=${fill_price:.2f}  entry=${pos_rec.entry_price:.2f}  pnl=${realized_pnl:+.0f}')
                    state.close_position(decision.close_symbol, pnl=realized_pnl, outcome=outcome)
                else:
                    state.close_position(decision.close_symbol, outcome='sold')
            state.add_decision(ticker, strategy.name, DecisionRecord(
                ts=now_iso, session=SESSION, symbol=ticker, strategy=strategy.name,
                action=decision.action, reasoning=decision.reasoning,
                confidence=decision.confidence, market_outlook=decision.market_outlook,
                occ_symbol=decision.close_symbol,
                entry_price=decision.limit_price,
            ))
        else:
            print(f'  EXECUTOR RETURNED NONE -- no order placed')
            journal.log_event('order_skipped', {'symbol': ticker, 'strategy': strategy.name})
            state.add_decision(ticker, strategy.name, DecisionRecord(
                ts=now_iso, session=SESSION, symbol=ticker, strategy=strategy.name,
                action=decision.action, reasoning=decision.reasoning,
                confidence=decision.confidence, market_outlook=decision.market_outlook,
            ))
        state.save(STATE_FILE)
        print()

print('=== FINAL STATE ===')
data = json.loads(open(STATE_FILE).read())
for p in data['positions']:
    print(f'  [{p["symbol"]}/{p["strategy"]}] {p["occ_symbol"]}  qty={p["quantity"]}  entry=${p["entry_price"]}  expires={p["target_exit_date"]}')
