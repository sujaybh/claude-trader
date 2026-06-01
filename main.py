"""
investor-claude — LLM-driven multi-symbol options trader
Runs at market open (9:31 AM ET) and close (3:50 PM ET) on weekdays.
Three independent strategies per symbol: short (1-3 DTE), medium (4-14 DTE), long (15-45 DTE).
"""
from __future__ import annotations
import logging
import sys
from datetime import date, datetime
from pathlib import Path

import pytz
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import GetCalendarRequest

from config import Config
from data.market import fetch_market_snapshot
from data.news import fetch_news
from data.options import fetch_options_context
from llm.client import LLMClient
from llm.context import build_context
from llm.prompts import build_system_prompt, TradeDecision
from strategies.config import STRATEGIES, StrategyConfig
from state.portfolio import PortfolioState, PositionRecord, DecisionRecord, reconcile_state
from trading.executor import execute_decision
from trading.risk import RiskChecker
from journal.logger import JournalLogger
from universe.config import UNIVERSE, UniverseSymbol

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
log = logging.getLogger("investor")
ET = pytz.timezone("America/New_York")
STATE_FILE = Path(__file__).parent / "state" / "portfolio.json"


def _market_open_today(client: TradingClient) -> bool:
    today = str(date.today())
    return len(client.get_calendar(GetCalendarRequest(start=today, end=today))) > 0


def _run_strategy(
    session: str,
    strategy: StrategyConfig,
    market,
    news: list,
    state: PortfolioState,
    cfg: Config,
    llm: LLMClient,
    risk: RiskChecker,
    trading_client: TradingClient,
    journal: JournalLogger,
    symbol_cfg: UniverseSymbol,
) -> None:
    ticker = market.symbol
    tag = f"[{ticker}/{strategy.name.upper()}]"
    log.info("── %s strategy session ──", tag)

    # Options chain scoped to this strategy's DTE range + symbol's expiry schedule
    options = fetch_options_context(
        cfg, market.price,
        underlying=ticker,
        strike_radius_pct=symbol_cfg.strike_radius_pct,
        dte_min=strategy.dte_min,
        dte_max=strategy.dte_max,
        expiry_schedule=symbol_cfg.expiry_schedule,
    )
    log.info("%s expiry=%s  %d DTE", tag, options.expiration, options.dte)

    # Positions that belong ONLY to this strategy + symbol
    strategy_positions = state.get_positions(ticker, strategy.name)
    log.info("%s %d open position(s)", tag, len(strategy_positions))

    # Build focused context and system prompt for this strategy + symbol
    user_prompt = build_context(
        session, market, options, news, strategy_positions, strategy, state,
        symbol_cfg=symbol_cfg,
    )
    system_prompt = build_system_prompt(strategy, state, symbol=ticker, symbol_cfg=symbol_cfg)

    # LLM decision
    log.info("%s querying LLM...", tag)
    try:
        raw = llm.chat_json(system_prompt, user_prompt)
    except Exception as e:
        log.error("%s LLM call failed: %s", tag, e)
        journal.log_event("llm_error", {"symbol": ticker, "strategy": strategy.name, "error": str(e)})
        return

    try:
        decision = TradeDecision(**raw)
    except Exception as e:
        log.error("%s failed to parse LLM response: %s  raw=%s", tag, e, raw)
        journal.log_event("llm_parse_error", {
            "symbol": ticker, "strategy": strategy.name, "error": str(e), "raw": str(raw)[:500],
        })
        return

    # Stamp strategy and underlying on the decision (LLM doesn't output these)
    decision.strategy = strategy.name
    decision.underlying = ticker
    log.info("%s decision=%s  confidence=%.2f  outlook=%s",
             tag, decision.action.upper(), decision.confidence, decision.market_outlook)
    log.info("%s reasoning: %s", tag, decision.reasoning)
    journal.log_event("llm_decision", {**raw, "symbol": ticker, "strategy": strategy.name})

    # Risk check — uses strategy-specific thresholds, symbol+strategy-scoped positions,
    # and portfolio_state for global cap enforcement
    risk_result = risk.check(decision, market, strategy_positions, strategy, portfolio_state=state)
    journal.log_event("risk_check", {**risk_result, "symbol": ticker, "strategy": strategy.name})

    now_iso = datetime.now(ET).isoformat()

    if not risk_result["passed"]:
        log.warning("%s risk blocked: %s", tag, risk_result["reason"])
        state.add_decision(ticker, strategy.name, DecisionRecord(
            ts=now_iso, session=session, symbol=ticker, strategy=strategy.name,
            action=decision.action, reasoning=decision.reasoning,
            confidence=decision.confidence, market_outlook=decision.market_outlook,
        ))
        state.save(STATE_FILE)
        return

    if decision.action == "hold":
        log.info("%s HOLD — no action", tag)
        state.add_decision(ticker, strategy.name, DecisionRecord(
            ts=now_iso, session=session, symbol=ticker, strategy=strategy.name,
            action="hold", reasoning=decision.reasoning,
            confidence=decision.confidence, market_outlook=decision.market_outlook,
        ))
        state.save(STATE_FILE)
        return

    # Execute immediately
    log.info("%s executing order...", tag)
    order = execute_decision(trading_client, decision, cfg)

    if order:
        log.info("%s order submitted: id=%s  symbol=%s  qty=%s  status=%s",
                 tag, order.id, order.symbol, order.qty, order.status)
        journal.log_event("order_placed", {
            "symbol": ticker,
            "strategy": strategy.name,
            "order_id": str(order.id),
            "contract": order.symbol,
            "qty": str(order.qty),
            "side": str(order.side),
            "type": str(order.type),
            "status": str(order.status),
        })

        if decision.action in ("buy_call", "buy_put"):
            state.add_position(PositionRecord(
                occ_symbol=order.symbol,
                symbol=ticker,
                strategy=strategy.name,
                opened_at=now_iso,
                entry_price=decision.limit_price or 0.0,
                quantity=int(float(order.qty)),
                target_exit_date=decision.expiration or "",
                action=decision.action,
                reasoning=decision.reasoning,
                confidence=decision.confidence,
                order_id=str(order.id),
            ))
        elif decision.action == "sell_to_close" and decision.close_symbol:
            state.close_position(decision.close_symbol, outcome="sold")

        state.add_decision(ticker, strategy.name, DecisionRecord(
            ts=now_iso, session=session, symbol=ticker, strategy=strategy.name,
            action=decision.action, reasoning=decision.reasoning,
            confidence=decision.confidence, market_outlook=decision.market_outlook,
            occ_symbol=order.symbol if decision.action != "sell_to_close" else decision.close_symbol,
            entry_price=decision.limit_price,
        ))
    else:
        log.warning("%s executor returned None — no order placed", tag)
        journal.log_event("order_skipped", {
            "symbol": ticker, "strategy": strategy.name, "reason": "executor returned None",
        })
        state.add_decision(ticker, strategy.name, DecisionRecord(
            ts=now_iso, session=session, symbol=ticker, strategy=strategy.name,
            action=decision.action, reasoning=decision.reasoning,
            confidence=decision.confidence, market_outlook=decision.market_outlook,
        ))

    # Save after every strategy so a crash mid-session doesn't lose prior work
    state.save(STATE_FILE)


def run_session(session: str, cfg: Config, llm: ClaudeClient, risk: RiskChecker, journal: JournalLogger) -> None:
    log.info("══════════════ SESSION %s ══════════════", session.upper())

    trading_client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)

    try:
        if not _market_open_today(trading_client):
            log.info("Market is closed today — skipping session")
            journal.log_event("session_skipped", {"reason": "market closed"})
            return

        # Load and reconcile state once for the entire session
        state = PortfolioState.load(STATE_FILE)
        reconcile_state(state, trading_client, journal)
        state.last_updated = datetime.now(ET).isoformat()
        state.save(STATE_FILE)

        # Determine active symbol universe
        active_symbols = [
            s for s in UNIVERSE
            if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)
        ]
        log.info("Active universe (%d symbols): %s",
                 len(active_symbols), [s.ticker for s in active_symbols])

        journal.log_event("session_start", {
            "session": session,
            "universe": [s.ticker for s in active_symbols],
            "open_positions": len(state.positions),
        })

        # Loop over each symbol in the universe
        for symbol_cfg in active_symbols:
            ticker = symbol_cfg.ticker
            log.info("════ SYMBOL: %s ════", ticker)

            # Fetch per-symbol market snapshot
            try:
                market = fetch_market_snapshot(cfg, symbol=ticker)
                log.info("%s: $%s  (%+.2f%%)  VIXY: %s",
                         ticker, market.price, market.change_pct, market.vix_proxy)
            except Exception as e:
                log.error("[%s] failed to fetch market snapshot: %s", ticker, e)
                journal.log_event("symbol_error", {"symbol": ticker, "error": str(e)})
                continue

            # Fetch news relevant to this symbol (company + sector + peers + macro)
            news_tickers = list(
                {ticker}
                | set(symbol_cfg.sector_etfs)
                | set(symbol_cfg.peers)
                | {"SPY", "QQQ"}
            )
            try:
                news = fetch_news(cfg, symbols=news_tickers)
                log.info("[%s] %d news items", ticker, len(news))
            except Exception as e:
                log.error("[%s] failed to fetch news: %s", ticker, e)
                news = []

            journal.log_event("symbol_start", {
                "session": session,
                "symbol": ticker,
                "price": market.price,
                "change_pct": market.change_pct,
                "vix_proxy": market.vix_proxy,
            })

            # Run each strategy sequentially for this symbol
            for strategy in STRATEGIES:
                if strategy.name in symbol_cfg.skip_strategies:
                    log.info("[%s/%s] skipped (in skip_strategies)", ticker, strategy.name)
                    continue
                try:
                    _run_strategy(
                        session, strategy, market, news,
                        state, cfg, llm, risk, trading_client, journal,
                        symbol_cfg=symbol_cfg,
                    )
                except Exception as e:
                    log.error("[%s/%s] unhandled error: %s", ticker, strategy.name, e, exc_info=True)
                    journal.log_event("strategy_error", {
                        "symbol": ticker, "strategy": strategy.name, "error": str(e),
                    })

    except Exception as e:
        log.error("Unhandled session error: %s", e, exc_info=True)
        journal.log_event("session_error", {"error": str(e)})
    finally:
        journal.log_event("session_end", {"session": session})
        log.info("══════════════ SESSION %s END ══════════════", session.upper())


def main() -> None:
    cfg = Config.from_env()

    active = [s for s in UNIVERSE if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)]
    log.info("investor-claude starting up")
    log.info("LLM: %s:%s  model=%s", cfg.llm_host, cfg.llm_port, cfg.llm_model)
    log.info("Alpaca: %s  paper=%s", cfg.alpaca_base_url, cfg.paper_trading)
    log.info("Strategies: %s", ", ".join(f"{s.name}({s.dte_min}-{s.dte_max} DTE)" for s in STRATEGIES))
    log.info("Universe (%d symbols): %s", len(active), [s.ticker for s in active])

    llm     = LLMClient(cfg.llm_host, cfg.llm_port, cfg.llm_model)
    risk    = RiskChecker(cfg)
    journal = JournalLogger()

    scheduler = BlockingScheduler(timezone=ET)
    scheduler.add_job(
        run_session,
        trigger=CronTrigger(day_of_week="mon-fri", hour=9, minute=31, timezone=ET),
        args=["open", cfg, llm, risk, journal],
        id="open_session",
        misfire_grace_time=120,
    )
    scheduler.add_job(
        run_session,
        trigger=CronTrigger(day_of_week="mon-fri", hour=15, minute=50, timezone=ET),
        args=["close", cfg, llm, risk, journal],
        id="close_session",
        misfire_grace_time=120,
    )

    log.info("Scheduler started — open at 09:31 ET, close at 15:50 ET")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Scheduler stopped")


if __name__ == "__main__":
    main()
