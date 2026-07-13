"""Step 3: Execute merged decisions from per-ticker agents.

Usage:
    python step3.py open   # morning session (default)
    python step3.py close  # close session

Edit DECISIONS dict below before running.
"""
import sys
import os
import json
import pytz
from datetime import datetime

SESSION = sys.argv[1] if len(sys.argv) > 1 else 'open'

ET = pytz.timezone('America/New_York')

# PASTE MERGED DECISIONS FROM PER-TICKER AGENTS HERE - CLOSE 2026-07-13 League Arm 0
# Active universe (8 tickers via TRADE_UNIVERSE): SPY, SOXX, SMH, NVDA, AMD, AVGO, TSM, MU
# 1 open position (SOXX/medium put, opened today, +21.5% unrealized). VIXY 21.06 normal.
# Broad semi rout on Iran/Strait of Hormuz escalation (US military resumes blockade 7/14):
# SOXX -4.95%, MU -5.02%, SMH -4.29%, AMD -4.25%, AVGO -3.65%, NVDA -3.29%, TSM -2.92% vs
# SPY -0.87%. Nothing clears the CLOSE-session 0.72+ confidence bar for a new entry; the
# SOXX/medium put stays held per Rule 6 (below 40% TP) and Rule 11 (opened today, in gain
# not loss).
DECISIONS = {
 'SPY/short':  {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.60, 'market_outlook': 'bearish',
                'reasoning': 'No open short position. Price ground down from 752.62 to 748.39 (-0.87%) but the last 8 five-min bars show a slow, low-thrust drift with a bounce off the 748.22 low into the close, not a sharp breakdown. Iran blockade headline mainly hitting semis, not SPY broadly. CLOSE session requires conf>=0.80 for new entries; this modest, decelerating grind does not clear that bar.'},
 'SPY/medium': {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.65, 'market_outlook': 'bearish',
                'reasoning': "Today's -4.23 (-0.87%) close breaks a 4-session uptrend, and the Iran blockade escalation plus sector-specific semi rout add a bearish tilt. But the SPY-specific move is modest, VIXY at 21.06 is elevated-normal, and Fed commentary (Waller) was neutral/credibility-affirming. Not enough conviction to clear the 0.80 confidence bar required for a new CLOSE-session entry."},
 'SPY/long':   {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.50, 'market_outlook': 'neutral',
                'reasoning': 'ATM call and put both N/A for the 16-DTE target expiry - no chain available, execution impossible regardless of macro thesis. No open long position to close.'},
 'SOXX/medium':{'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.55, 'market_outlook': 'bearish',
                'reasoning': 'Existing SOXX260717P00560000 put (qty=5, opened today) is +21.5% unrealized, below the 40% take-profit bar, and Rule 11 blocks same-day medium exits absent a loss. The bearish catalyst (Iran/Strait of Hormuz blockade resuming 7/14, broad semi rout) is still intact into tomorrow, not an event-driven spike likely to reverse overnight. No new entry: would violate same-direction rule or fight the existing position and macro thesis with no edge to clear conf>=0.80.'},
 'SOXX/long':  {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.50, 'market_outlook': 'bearish',
                'reasoning': "No open long position. 5-day daily closes remain a violent whipsaw with no confirmed multi-week trend. Today's drop is real but ATM spreads are wide (>10%), a liquidity concern. Confidence falls short of the 0.80 CLOSE-session bar for opening."},
 'SMH/medium': {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.62, 'market_outlook': 'bearish',
                'reasoning': 'SMH -4.29% is the sharpest single-day drop in the 5-day window and is real sector-specific stress, but the move has already largely played out intraday rather than accelerating into the close, and the 5-day bars remain a violent whipsaw with no clean directional trend. ATM/nearby spreads are wide, a liquidity red flag, and CLOSE session requires conf>=0.80 to open. No existing position to manage. Staying flat.'},
 'SMH/long':   {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.55, 'market_outlook': 'neutral',
                'reasoning': "No multi-week thesis supports a new 18-DTE position: the 5-day trend nets choppy/roughly flat-to-down once the mid-week whipsaw is netted out. Today's drop is driven by an unconfirmed geopolitical catalyst, too event-driven and short-horizon to justify a 15-45 DTE thesis trade. Wide spreads and CLOSE session's 0.80 bar not cleared. No open position to manage."},
 'NVDA/medium':{'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.58, 'market_outlook': 'neutral',
                'reasoning': 'NVDA closed near the session low, down -3.29%, reversing earlier-session resilience as the broad semi rout deepened into the close. Meta/xAI AI-moat news is an idiosyncratic bullish counterweight, and the last 40 minutes show consolidation rather than continued breakdown. Overnight geopolitical gap risk (Iran blockade effective tomorrow) is elevated and two-sided. No existing position to defend. Individual-stock CLOSE bar (raised) not cleared.'},
 'NVDA/long':  {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.53, 'market_outlook': 'neutral',
                'reasoning': "5-day daily bars remain a choppy range, not a confirmed multi-week directional thesis; today's pullback is within the recent band rather than breaking it. Macro backdrop is genuinely two-sided (sector-specific bearish pressure vs durable idiosyncratic bullish AI-moat support). No existing long position. Close-session bar not cleared; staying flat pending geopolitical resolution."},
 'AMD/medium': {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.58, 'market_outlook': 'neutral',
                'reasoning': "No open position to manage. AMD -4.25% is part of a broad, Iran/Hormuz-driven sector rout (not AMD-specific fundamentals) on top of a choppy 4-day range - no clean directional edge. ATM spreads wide on both sides (liquidity red flags). TD Cowen's bullish $675 PT is offset by broader risk-off tape and doesn't clear the elevated CLOSE-session bar for an individual stock. Staying flat."},
 'AMD/long':   {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.53, 'market_outlook': 'neutral',
                'reasoning': "No open long position. 5-day daily bars remain range-bound/choppy with today's pullback erasing much of the recent bounce - no established multi-week directional thesis. ATM spreads wide. TD Cowen's $675 PT is constructive but sits against unresolved sector-wide stress. Confidence doesn't clear the elevated CLOSE-session bar."},
 'AVGO/medium':{'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.58, 'market_outlook': 'bearish',
                'reasoning': 'AVGO -3.65%, closing near the session low, breaking the prior 4-day uptrend driven by the Apple-Broadcom deal catalyst. Looks like sector-wide contagion rather than an AVGO-specific fundamental break, so the bullish thesis is not invalidated, just overridden by macro risk. Both ATM spreads exceed the liquidity threshold. Signal genuinely mixed; CLOSE-session 0.80 bar not met either direction. No existing position. Standing aside.'},
 'AVGO/long':  {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.52, 'market_outlook': 'bullish',
                'reasoning': "Multi-week thesis remains genuinely split: the Apple-Broadcom deal is a durable bullish catalyst, but today's drop breaks the prior uptrend and coincides with a broad, macro-driven semi rout tied to Iran/Hormuz that could persist over the 18-DTE window. ATM spreads wide on both sides. No open position; conflicting signals don't clear the 0.80 bar. Holding."},
 'TSM/medium': {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.45, 'market_outlook': 'bearish',
                'reasoning': 'No open position. TSM -2.92%, part of the broad semi rout (Iran/Hormuz), not TSM-specific fundamentals. Earnings-proximity flag from earlier sessions still applies (Hard Rule 10 needs conf>=0.85), and CLOSE-session 0.80 bar is not cleared. ATM put spread wide (liquidity concern). Choppy-to-down trend, not a clean momentum setup to chase into an event-risk window.'},
 'TSM/long':   {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.42, 'market_outlook': 'bearish',
                'reasoning': "No open long position. Multi-week trend choppy and net negative; today's drop extends that pattern within the broad semi selloff tied to geopolitical risk rather than a TSM-specific thesis change. Earnings-proximity flag still applies (Hard Rule 10 needs conf>=0.85); CLOSE-session 0.80 bar not cleared given the lack of a confirmed multi-week directional thesis."},
 'MU/medium':  {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.58, 'market_outlook': 'bearish',
                'reasoning': "No open MU/medium position. MU is the day's worst performer (-5.02%) on macro/sector-wide Iran-blockade risk rather than a company-specific catalyst, but the 5-day tape is a violent whipsaw with no clean trend, and the last 12 5-min bars show stabilization off the session low rather than confirming continued breakdown. ATM spreads wide (well above liquidity bar). CLOSE-session bar for an individual stock not cleared. Holding."},
 'MU/long':    {'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None, 'order_type': None, 'limit_price': None, 'close_symbol': None, 'confidence': 0.50, 'market_outlook': 'neutral',
                'reasoning': "No open MU/long position. A 15-45 DTE thesis needs an established multi-week trend, but the 5-day close-to-close move is essentially flat inside a brutal round-trip whipsaw, not a directional trend - today's -5% is sector-wide semi weakness (Iran/Hormuz), not an MU-specific structural break. No confirmed catalyst justifies a new position at the elevated CLOSE-session bar. Holding and waiting for the trend to clarify."},
}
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

# Sync state against Alpaca before any decisions — kills phantom positions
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
                # Can't route through UNIVERSE loop — execute directly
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
        print(f'-- [{ticker}/{strategy.name.upper()}] --')

        # Forced stop-loss overrides LLM decision; otherwise use DECISIONS or hold
        raw = FORCED_SELLS.get(key) or DECISIONS.get(key, _HOLD)
        options = fetch_options_context(
            cfg, market.price, underlying=ticker,
            strike_radius_pct=symbol_cfg.strike_radius_pct,
            dte_min=strategy.dte_min, dte_max=strategy.dte_max,
            expiry_schedule=symbol_cfg.expiry_schedule,
        )
        strategy_positions = state.get_positions(ticker, strategy.name)

        decision = TradeDecision(**raw)
        decision.strategy = strategy.name
        decision.underlying = ticker
        print(f'  {decision.action.upper()}  conf={decision.confidence:.2f}  {decision.market_outlook}')
        print(f'  {decision.reasoning[:120]}')

        risk_result = risk.check(decision, market, strategy_positions, strategy, portfolio_state=state)
        journal.log_event('llm_decision', {**raw, 'symbol': ticker, 'strategy': strategy.name})
        # League export: Arm 7 (Mirror) reads these
        _league_dir = os.path.join('experiments', 'arms', 'arm0', 'decisions')
        os.makedirs(_league_dir, exist_ok=True)
        _dec_file = f"{datetime.now(ET).strftime('%Y-%m-%d')}_{SESSION}_{ticker}_{strategy.name}.json"
        with open(os.path.join(_league_dir, _dec_file), 'w', encoding='utf-8') as _f:
            json.dump({
                'arm': 'arm0', 'date': datetime.now(ET).strftime('%Y-%m-%d'), 'session': SESSION,
                'model': 'claude', 'ticker': ticker, 'strategy': strategy.name,
                'action': raw.get('action'), 'direction': ('call' if raw.get('action') == 'buy_call'
                           else 'put' if raw.get('action') == 'buy_put' else None),
                'occ': raw.get('close_symbol'), 'qty': raw.get('quantity'),
                'expiration': raw.get('expiration'), 'strike': raw.get('strike'),
                'rationale': (raw.get('reasoning') or '')[:300], 'meta': {}
            }, _f, indent=2)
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

        if decision.action == 'hold':
            print(f'  HOLD -- no order')
            state.add_decision(ticker, strategy.name, DecisionRecord(
                ts=now_iso, session=SESSION, symbol=ticker, strategy=strategy.name,
                action='hold', reasoning=decision.reasoning,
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
            if decision.action in ('buy_call', 'buy_put'):
                state.add_position(PositionRecord(
                    occ_symbol=order.symbol, symbol=ticker, strategy=strategy.name,
                    opened_at=now_iso, entry_price=decision.limit_price or 0.0,
                    quantity=int(float(order.qty)), target_exit_date=decision.expiration or '',
                    action=decision.action, reasoning=decision.reasoning,
                    confidence=decision.confidence, order_id=str(order.id),
                ))
            elif decision.action == 'sell_to_close' and decision.close_symbol:
                # Compute real P&L from fill price so stats are accurate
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
                occ_symbol=order.symbol if decision.action != 'sell_to_close' else decision.close_symbol,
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
