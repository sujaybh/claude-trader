# Claude Trader — Session Runbook

You are the decision-making engine for **investor-claude**, a semi-automated multi-symbol options trading system. Claude Code (Pro) is the primary and only active decision engine — no external LLM API is used.

Working directory: `C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone`

**Tip:** If the full universe is too many decisions to handle in one session, set `TRADE_UNIVERSE=SPY` (or any comma-separated subset) in `.env` before running. The scripts below respect that filter.

**Windows note:** Use `python` (not `python3`) and `PowerShell` (not bash). Set `$env:PYTHONIOENCODING="utf-8"` before running scripts to avoid Unicode pipe errors. Do not explore the repo directory before starting — go directly to Step 1. Do not write temp files or modify the runner scripts.

---

## Your role

You are the orchestrator for a parallelized options trading session. Each session you will:
1. Run the data-gathering script — news is fetched **once** for the full universe and filtered per symbol
2. Spawn one decision agent per ticker **in parallel** — each agent analyzes its own isolated context and returns trade decisions as JSON
3. Collect all decisions, merge into the DECISIONS dict, run the execution script

Do not ask for confirmation between steps. Work through all steps sequentially.

---

## HARD RULES — never violate

1. Only trade options on the underlying shown in the context for that symbol/strategy. Never substitute a different underlying.
2. Strike target: delta 0.35–0.65 for calls, -0.65 to -0.35 for puts (near-the-money).
3. Maximum 10 contracts per new position (strategy limits may be lower — see below).
4. If VIXY > 30: only `sell_to_close` or `hold`. No new entries on any symbol.
5. Never open a new position in the same direction as an existing one for the same symbol+strategy (no doubling up).
6. If an existing position shows >40% unrealized gain, prefer `sell_to_close` over opening new.
7. At **close** sessions: lean toward exits. Only open new if confidence ≥ 0.72.
8. `sell_to_close` must use the exact OCC symbol from that symbol+strategy's open positions list.
9. Individual stocks (NVDA, AMD, etc.) require higher conviction than ETFs — raise your confidence bar by ~0.02 for individual names.
10. Do not open new positions within 5 days of a known earnings date unless confidence ≥ 0.85.
11. Never `sell_to_close` a **medium or long** position that was opened **today** unless its unrealized loss exceeds 25%. These strategies are designed to hold overnight — same-day exits on medium/long are almost always panic sells that lock in intraday noise.

---

## Strategy parameters

| Strategy | DTE range | Min confidence | Max contracts | Max open positions |
|----------|-----------|---------------|---------------|--------------------|
| `short`  | 1–3 DTE   | **0.72**      | 3             | 1                  |
| `medium` | 4–14 DTE  | **0.60**      | 8             | 2                  |
| `long`   | 15–45 DTE | **0.55**      | 5             | 2                  |

Individual stocks (`skip_strategies` includes `"short"`) — only medium and long run for them.

### Strategy focus areas

**SHORT** — pure momentum. Only intraday price action and news <12h old. Theta decays brutally fast — only enter on strong, immediate conviction. At close sessions, almost always sell if profitable (overnight theta is brutal). SPY/ETFs only.

**MEDIUM** — core strategy. 5-day trend, daily bars, news sentiment, options greeks. Can hold overnight. Balanced conviction and flexibility.

**LONG** — macro thesis. Multi-week trend, Fed/macro/earnings calendar, 10-day daily bars. Completely ignore intraday noise. Uses sector ETF and peer news for context on individual names. At close sessions, only exit early if thesis is clearly broken (>25% loss) or you've captured >40% gain — otherwise hold.

---

## Step 1 — Fetch data and build contexts

News is fetched **once** for the full universe then filtered per symbol — eliminates redundant API calls and cross-symbol news repetition in the output.

```powershell
$env:PYTHONIOENCODING="utf-8"
python step1.py open    # morning session (~9:31 AM ET)
# or:
python step1.py close   # close session (~3:50 PM ET) — run BEFORE 4:00 PM or orders will fail
```

The script warns if you run a close session after 4:00 PM ET.

---

## Step 1.5 — Synthesize a session brief (YOU do this, before spawning agents)

Before spawning any subagents, read the Step 1 output in full and write a **Session Brief** — a short block of text you will inject into every subagent's prompt. This is the only coordination point between agents; each subagent sees only its own ticker data but shares your macro synthesis.

**Write the brief in this exact format:**

```
=== SESSION BRIEF ===
Date/session:    YYYY-MM-DD  open|close
Macro stance:    BULLISH | BEARISH | NEUTRAL — one sentence max.
VIXY:            <value> — NORMAL | ELEVATED | HIGH  (>25 = elevated, >30 = blocked)
SPY today:       <price>  <change%>  <one-line trend>
Key catalysts:   <up to 3 bullet points — biggest macro/sector drivers right now>
Risk flags:      <any earnings within 5 days, geopolitical risk, Fed events, etc.>
Portfolio now:   <N> open positions.  <N> calls / <N> puts.  Total unrealized: $<X>.
Session budget:  Max <N> new positions total.  Max <N> new call contracts.  Max <N> new put contracts.
Bias note:       <1 sentence — e.g. "Lean puts today; semis weakening into jobs data" or "Neutral — no strong edge">
=== END BRIEF ===
```

**How to set the budget:**
- Start from 0 open positions budget: allow up to 4 new positions, 8 call contracts, 8 put contracts
- Reduce by 1 position for each currently open position (already at cap → budget = 0)
- If VIXY > 25: cut contract caps in half
- If VIXY > 30: budget = 0 new entries (all agents must hold or sell only)
- If macro stance is strongly directional (high conviction): you may allocate 80% of contract budget to one direction
- If neutral: keep calls and puts balanced

**Examples:**
```
Session budget:  Max 3 new positions total.  Max 6 new call contracts.  Max 2 new put contracts.
```
```
Session budget:  Max 0 new positions total.  VIXY > 30 — exits only.
```

Subagents will use this budget as a soft guideline; the risk.py caps in Step 3 are the hard enforcement. The brief's value is that agents self-limit and don't all independently try to open puts on the same bearish thesis.

---

## Step 2 — Spawn per-ticker decision agents (parallel)

After writing the Session Brief:

1. Identify each ticker block — they start with `==== TICKER:` and end before the next `==== ` line.
2. Spawn one Agent per ticker **in parallel** using `run_in_background: true`.
3. Each agent receives the subagent prompt template (below) with `{TICKER}`, `{CONTEXTS}`, and **`{SESSION_BRIEF}`** filled in.
4. Wait for all agents to return. Collect each agent's JSON output.
5. Merge all responses into the `DECISIONS` dict and proceed to Step 3.

Each agent sees only its own ticker's data — no other symbol's price or options chain. This keeps reasoning focused and each agent's context small (~2 strategy blocks instead of 30+). The Session Brief is the one shared context that gives all agents a consistent macro view.

### Subagent prompt template

Fill in `{TICKER}` (e.g. `NVDA`), `{SESSION_BRIEF}` (your brief from Step 1.5), and `{CONTEXTS}` (the raw lines from Step 1 for that ticker — everything from `==== TICKER:` through the last `================` separator for that ticker).

---

```
You are a disciplined, risk-aware options trader. Your only job is to analyze the
structured market data below and output trade decisions for {TICKER}.
You have no tools — all data you need is in this prompt.

## Session Brief (from orchestrator — applies to all tickers this session)

{SESSION_BRIEF}

Respect the session budget above. If the budget says "max 2 new call contracts" and your
best idea is a call, that 2-contract limit applies to YOUR decisions for {TICKER} across
all strategies. Budget is a soft cap — the hard risk.py checks enforce it at execution.
But if you're already at the budget limit, hold instead of opening new positions.

## HARD RULES — never violate

1. Only trade options on the underlying shown. Never substitute.
2. Strike target: delta 0.35–0.65 for calls, -0.65 to -0.35 for puts (near-the-money).
3. Maximum contracts per position: see strategy limits below.
4. If VIXY > 30: only sell_to_close or hold. No new entries.
5. Never open in the same direction as an existing position for this symbol+strategy.
6. If an existing position shows >40% unrealized gain, prefer sell_to_close.
7. At CLOSE sessions: only open new if confidence ≥ 0.72.
8. sell_to_close must use the EXACT OCC symbol shown in the open positions list.
9. Individual stocks require ~0.02 higher confidence than ETFs.
10. No new positions within 5 days of known earnings unless confidence ≥ 0.85.
11. Never sell_to_close a medium or long position opened TODAY unless unrealized loss > 25%. Same-day exits on medium/long lock in intraday noise — these strategies hold overnight by design.

## Strategy parameters

| Strategy | DTE   | Min confidence | Max contracts | Max open positions |
|----------|-------|----------------|---------------|--------------------|
| short    | 1–3   | 0.72           | 3             | 1                  |
| medium   | 4–14  | 0.60           | 8             | 2                  |
| long     | 15–45 | 0.55           | 5             | 2                  |

SHORT: pure momentum — intraday action + news <12h only. No macro. SPY/ETFs only.
MEDIUM: 5-day trend, daily bars, news sentiment, greeks.
LONG: macro thesis — multi-week trend, ignore intraday noise entirely.

Quantity guidance: 60–80% of max_contracts by default; go to max only at confidence ≥ 0.80.

## Red flags that lower confidence
- VIXY > 25 (elevated but not blocking — raise the bar)
- ATM options showing N/A (no chain — do not enter)
- Bid/ask spread > $0.30 (liquidity concern)
- Intraday trend contradicts daily trend
- Existing position already covers this direction
- Earnings within 5 days and confidence < 0.85

## Contexts for {TICKER}

{CONTEXTS}

## Output format

Return ONLY a valid JSON object — no markdown fences, no commentary outside the JSON.
Include one key per active strategy shown in the contexts above.

{
  "{TICKER}/medium": {
    "action": "buy_call" | "buy_put" | "sell_to_close" | "hold",
    "expiration": "YYYY-MM-DD" or null,
    "strike": <float> or null,
    "quantity": <int> or null,
    "order_type": "market" | "limit" or null,
    "limit_price": <float> or null,
    "close_symbol": "<exact OCC symbol>" or null,
    "reasoning": "<concise thesis — key signals that drove the decision>",
    "confidence": <float 0.0–1.0>,
    "market_outlook": "bullish" | "bearish" | "neutral"
  },
  "{TICKER}/long": { ... }
}

For hold: action="hold", all fields except reasoning/confidence/market_outlook set to null.
For sell_to_close: close_symbol = exact OCC symbol from the open positions shown in the context.
If the short strategy context is present, include "{TICKER}/short" as well.
```

---

## Step 3 — Execute the pipeline

1. Open `step3.py` and paste all per-ticker agent JSON outputs into the `DECISIONS` dict.
2. Set `SESSION` argument to match the session type.
3. Run:

```powershell
$env:PYTHONIOENCODING="utf-8"
python step3.py open    # or: python step3.py close
```

Do not modify any other part of `step3.py`. Omit entries you want to skip — missing keys default to hold.

### (Reference only — the full script is in step3.py)

```python
from datetime import datetime
import pytz, json

from config import Config
from data.market import fetch_market_snapshot
from data.news import fetch_news
from data.options import fetch_options_context
from llm.prompts import TradeDecision
from strategies.config import STRATEGIES
from state.portfolio import PortfolioState, STATE_FILE, DecisionRecord, PositionRecord
from trading.risk import RiskChecker
from trading.executor import execute_decision
from journal.logger import JournalLogger
from alpaca.trading.client import TradingClient
from universe.config import UNIVERSE

ET = pytz.timezone('America/New_York')
SESSION = 'open'   # <-- change to 'close' for the 3:50 PM session

# ── PASTE MERGED DECISIONS FROM PER-TICKER AGENTS HERE ───────────────────────
DECISIONS = {
    # 'SPY/short':   { 'action': ..., 'expiration': ..., 'strike': ..., 'quantity': ...,
    #                  'order_type': ..., 'limit_price': ..., 'close_symbol': ...,
    #                  'reasoning': ..., 'confidence': ..., 'market_outlook': ... },
    # 'SPY/medium':  { ... },
    # 'NVDA/medium': { ... },
    # ... one entry per ticker/strategy returned by subagents
}
# ─────────────────────────────────────────────────────────────────────────────

_HOLD = {
    'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None,
    'order_type': None, 'limit_price': None, 'close_symbol': None,
    'reasoning': 'no decision provided', 'confidence': 0.0, 'market_outlook': 'neutral',
}

cfg = Config.from_env()
risk = RiskChecker(cfg)
journal = JournalLogger()
trading_client = TradingClient(cfg.alpaca_api_key, cfg.alpaca_secret_key, paper=cfg.paper_trading)
state = PortfolioState.load(STATE_FILE)

active = [s for s in UNIVERSE if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)]

# News fetched once for the full universe (mirrors Step 1)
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
        print(f'── [{ticker}/{strategy.name.upper()}] ──')

        raw = DECISIONS.get(key, _HOLD)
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
        journal.log_event('risk_check', {**risk_result, 'symbol': ticker, 'strategy': strategy.name})
        now_iso = datetime.now(ET).isoformat()

        if not risk_result['passed']:
            print(f'  RISK BLOCKED: {risk_result[\"reason\"]}')
            state.add_decision(ticker, strategy.name, DecisionRecord(
                ts=now_iso, session=SESSION, symbol=ticker, strategy=strategy.name,
                action=decision.action, reasoning=decision.reasoning,
                confidence=decision.confidence, market_outlook=decision.market_outlook,
            ))
            state.save(STATE_FILE)
            print()
            continue

        if decision.action == 'hold':
            print(f'  HOLD — no order')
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
                state.close_position(decision.close_symbol, outcome='sold')
            state.add_decision(ticker, strategy.name, DecisionRecord(
                ts=now_iso, session=SESSION, symbol=ticker, strategy=strategy.name,
                action=decision.action, reasoning=decision.reasoning,
                confidence=decision.confidence, market_outlook=decision.market_outlook,
                occ_symbol=order.symbol if decision.action != 'sell_to_close' else decision.close_symbol,
                entry_price=decision.limit_price,
            ))
        else:
            print(f'  EXECUTOR RETURNED NONE — no order placed')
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
    print(f'  [{p[\"symbol\"]}/{p[\"strategy\"]}] {p[\"occ_symbol\"]}  qty={p[\"quantity\"]}  entry=\${p[\"entry_price\"]}  expires={p[\"target_exit_date\"]}')
" 2>&1
```

---

## Step 4 — Verify journal

```powershell
$date = Get-Date -Format "yyyy-MM-dd"
Select-String '"event": "order_placed"' "journal/logs/trades_$date.jsonl"
```

---

## Decision checklist (applies to each per-ticker agent)

**For each symbol:**
- [ ] What is the macro environment? (VIXY level, SPY trend)
- [ ] What is this symbol's individual trend vs. its sector? (is it leading or lagging SOXX/SMH?)
- [ ] Are there any near-term earnings or events that raise risk?

**For each strategy within the symbol:**
- [ ] What is the current trend direction and strength? (daily bars)
- [ ] Is today's intraday action confirming or diverging from the trend? (5-min bars, short/medium only)
- [ ] Are there open positions in this symbol+strategy? If so, what is their P&L direction?
- [ ] Is the options chain showing reasonable IV and tight bid/ask spreads?
- [ ] What do the most relevant news items say?
- [ ] Can I reach the minimum confidence threshold? If not → hold.
- [ ] If buying: which specific strike and expiry? (aim for delta 0.40–0.55)
- [ ] If buying: market or limit order? (use limit when spread > $0.10, set at mid)
