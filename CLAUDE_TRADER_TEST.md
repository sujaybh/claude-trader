# Claude Trader — TEST Session Runbook

**This is the test/after-hours runbook.** Use this when markets are closed or when you want to do a dry run. Orders will NOT be placed — execution is simulated and logged only. All decisions, blockers, and Windows compatibility issues are written to a session log file at `journal/logs/test_session_YYYY-MM-DD_HHMMSS.md`.

Working directory: `C:\Users\Sujay Bhilegaonkar\Documents\claude-trader-clone`

**Tip:** Set `TRADE_UNIVERSE=SPY` (or any comma-separated subset) in `.env` to limit the run to a subset of symbols.

**Windows note:** Use `python` (not `python3`) and `PowerShell` (not bash). Set `$env:PYTHONIOENCODING="utf-8"` before running scripts. Do not explore the repo directory before starting — go directly to Step 1. Do not write temp files or modify the runner scripts.

---

## Your role in a test session

You are running a **dry-run** of the full pipeline. You will:
1. Run Step 1 to fetch live market data (or as live as available — after hours, prices may be EOD)
2. Make decisions exactly as you would in a live session — apply all HARD RULES and strategy parameters in full
3. **Simulate** Step 3 — log what orders WOULD have been placed, but do not call `execute_decision()`
4. Throughout: log every operation, decision, and anything that looks broken or poorly designed for Windows

Because this is after hours, note the following data quality caveats in your log:
- Options chains after 4:15 PM ET may show stale quotes or no bid/ask
- VIXY / market prices are EOD snapshots, not live
- DTE calculations are still correct (calendar-based)
- Treat any `N/A` options data as you would during a live session (do not enter)

---

## Logging requirement

Before taking any action, open the session log file:

```powershell
$env:PYTHONIOENCODING="utf-8"
$timestamp = Get-Date -Format "yyyy-MM-dd_HHmmss"
$logfile = "journal/logs/test_session_$timestamp.md"
New-Item -ItemType File -Path $logfile -Force | Out-Null
Write-Output "# Test Session Log — $(Get-Date)" >> $logfile
Write-Output "Mode: DRY RUN (after hours)" >> $logfile
Write-Output "" >> $logfile
```

Throughout the session, append to this file using:

```powershell
"[HH:MM] your note here" >> $logfile
```

Log the following categories — use these exact section headers in the file:

### Sections to log

**## Operations** — every tool call or script run, in order. One line each:
```
[HH:MM] STEP1: ran step1.py close — output: N lines
[HH:MM] DECISION SPY/medium: buy_call conf=0.71 — WOULD PLACE (dry run)
[HH:MM] DECISION NVDA/long: hold — confidence below threshold
```

**## Windows Issues** — anything you notice that doesn't work cleanly on Windows. Be specific:
```
- step1.py: `python3` in CLAUDE_TRADER.md doesn't resolve on Windows — must use `python`
- step3.py: box-drawing chars (──, ====) in print() cause pipe encoding errors in PowerShell without PYTHONIOENCODING=utf-8
- journal grep command uses bash date substitution — doesn't work in PowerShell
```
Log issues as you encounter them, not at the end.

**## Simulated Orders** — the exact orders that WOULD have been placed in a live session:
```
WOULD PLACE: buy_call NVDA 2026-06-06 $135 x5 limit=$4.20 conf=0.73
WOULD CLOSE: sell_to_close AVGO260605C00437500 x4
BLOCKED (risk): SPY/short — VIXY 31.2 > 30, no new entries
BLOCKED (confidence): AMD/medium — conf 0.58 < 0.60 threshold
HOLD: TSM/medium — no signal
```

**## Data Quality Notes** — anything suspicious in the fetched data:
```
- NVDA options chain: bid/ask N/A for all strikes — after-hours, chain stale
- MU/long: expiration shows 2026-06-12, DTE=11 — correct
- QCOM: price $158.22 (EOD snapshot)
```

**## Open Issues** — things that need fixing before the next live session:
```
- AVGO/medium sell must be placed at open 2026-06-02 (was deferred from 2026-06-01 close)
- step3.py DECISIONS dict must be manually edited — no in-place patching
```

---

## HARD RULES — never violate (same as live)

1. Only trade options on the underlying shown in the context for that symbol/strategy.
2. Strike target: delta 0.35–0.65 for calls, -0.65 to -0.35 for puts.
3. Maximum contracts: see strategy table.
4. If VIXY > 30: only `sell_to_close` or `hold`. No new entries.
5. Never open in the same direction as an existing position for the same symbol+strategy.
6. If an existing position shows >40% unrealized gain, prefer `sell_to_close`.
7. At **close** sessions: only open new if confidence ≥ 0.72.
8. `sell_to_close` must use the exact OCC symbol from the open positions list.
9. Individual stocks require ~0.02 higher confidence than ETFs.
10. No new positions within 5 days of known earnings unless confidence ≥ 0.85.

---

## Strategy parameters (same as live)

| Strategy | DTE range | Min confidence | Max contracts | Max open positions |
|----------|-----------|---------------|---------------|--------------------|
| `short`  | 1–3 DTE   | **0.72**      | 3             | 1                  |
| `medium` | 4–14 DTE  | **0.60**      | 8             | 2                  |
| `long`   | 15–45 DTE | **0.55**      | 5             | 2                  |

---

## Step 1 — Fetch data

```powershell
$env:PYTHONIOENCODING="utf-8"
python step1.py close   # use 'open' or 'close' to match the session type you're simulating
```

Log: `[HH:MM] STEP1: ran step1.py <session> — N lines output`

Note any errors, warnings, or unexpected output in **## Windows Issues** or **## Data Quality Notes**.

The script will warn that it's after hours. That is expected — continue.

---

## Step 2 — Spawn per-ticker decision agents (parallel, same as live)

After reading the Step 1 output:

1. Identify each ticker block — they start with `==== TICKER:` and end before the next `==== ` line.
2. Spawn one Agent per ticker **in parallel** using `run_in_background: true`.
3. Each agent receives the subagent prompt template (below) with `{TICKER}` and `{CONTEXTS}` filled in.
4. Wait for all agents to return. Collect each agent's JSON output.
5. Merge all responses into the `DECISIONS` dict and proceed to Step 3.

Log each spawned agent: `[HH:MM] SPAWNED agent for {TICKER}`
Log each returned decision: `[HH:MM] RECEIVED {TICKER} decisions`

### Subagent prompt template

Fill in `{TICKER}` and `{CONTEXTS}` (raw lines from Step 1 for that ticker).

```
You are a disciplined, risk-aware options trader. Your only job is to analyze the
structured market data below and output trade decisions for {TICKER}.
You have no tools — all data you need is in this prompt.

NOTE: This is a TEST/DRY-RUN session. Data may be EOD or stale (after hours).
Apply all rules exactly as you would for a live session. Mark any decisions that
you'd make differently due to stale data with a "DATA_CAVEAT" note in reasoning.

## HARD RULES — never violate

1. Only trade options on the underlying shown. Never substitute.
2. Strike target: delta 0.35–0.65 for calls, -0.65 to -0.35 for puts.
3. Maximum contracts per position: see strategy limits below.
4. If VIXY > 30: only sell_to_close or hold. No new entries.
5. Never open in the same direction as an existing position for this symbol+strategy.
6. If an existing position shows >40% unrealized gain, prefer sell_to_close.
7. At CLOSE sessions: only open new if confidence >= 0.72.
8. sell_to_close must use the EXACT OCC symbol shown in the open positions list.
9. Individual stocks require ~0.02 higher confidence than ETFs.
10. No new positions within 5 days of known earnings unless confidence >= 0.85.

## Strategy parameters

| Strategy | DTE   | Min confidence | Max contracts | Max open positions |
|----------|-------|----------------|---------------|--------------------|
| short    | 1-3   | 0.72           | 3             | 1                  |
| medium   | 4-14  | 0.60           | 8             | 2                  |
| long     | 15-45 | 0.55           | 5             | 2                  |

SHORT: pure momentum — intraday action + news <12h only.
MEDIUM: 5-day trend, daily bars, news sentiment, greeks.
LONG: macro thesis — multi-week trend, ignore intraday noise.

Quantity guidance: 60-80% of max_contracts by default; go to max only at confidence >= 0.80.

## Red flags that lower confidence
- VIXY > 25 (elevated but not blocking)
- ATM options showing N/A (no chain — do not enter; note as DATA_CAVEAT if after hours)
- Bid/ask spread > $0.30
- Intraday trend contradicts daily trend
- Existing position already covers this direction
- Earnings within 5 days and confidence < 0.85

## Contexts for {TICKER}

{CONTEXTS}

## Output format

Return ONLY a valid JSON object — no markdown fences, no commentary outside the JSON.

{
  "{TICKER}/medium": {
    "action": "buy_call" | "buy_put" | "sell_to_close" | "hold",
    "expiration": "YYYY-MM-DD" or null,
    "strike": <float> or null,
    "quantity": <int> or null,
    "order_type": "market" | "limit" or null,
    "limit_price": <float> or null,
    "close_symbol": "<exact OCC symbol>" or null,
    "reasoning": "<concise thesis>",
    "confidence": <float 0.0-1.0>,
    "market_outlook": "bullish" | "bearish" | "neutral"
  },
  "{TICKER}/long": { ... }
}

For hold: action="hold", all other trade fields null.
For sell_to_close: close_symbol = exact OCC symbol from open positions.
If the short strategy context is present, include "{TICKER}/short" as well.
```

---

## Step 3 — Simulate execution (DRY RUN — no orders placed)

Edit the `DECISIONS` dict in `step3.py` with the merged agent outputs. Then run the **risk check only** — do not call `execute_decision()`.

Run this instead of `step3.py`:

```powershell
$env:PYTHONIOENCODING="utf-8"
python -c "
import json
from config import Config
from data.market import fetch_market_snapshot
from data.options import fetch_options_context
from llm.prompts import TradeDecision
from strategies.config import STRATEGIES
from state.portfolio import PortfolioState, STATE_FILE
from trading.risk import RiskChecker
from universe.config import UNIVERSE

cfg = Config.from_env()
risk = RiskChecker(cfg)
state = PortfolioState.load(STATE_FILE)

DECISIONS = PASTE_DECISIONS_HERE

_HOLD = {
    'action': 'hold', 'expiration': None, 'strike': None, 'quantity': None,
    'order_type': None, 'limit_price': None, 'close_symbol': None,
    'reasoning': 'no decision provided', 'confidence': 0.0, 'market_outlook': 'neutral',
}

active = [s for s in UNIVERSE if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)]

for symbol_cfg in active:
    ticker = symbol_cfg.ticker
    market = fetch_market_snapshot(cfg, symbol=ticker)

    for strategy in STRATEGIES:
        if strategy.name in symbol_cfg.skip_strategies:
            continue
        key = f'{ticker}/{strategy.name}'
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
        risk_result = risk.check(decision, market, strategy_positions, strategy, portfolio_state=state)

        status = 'WOULD PLACE' if risk_result['passed'] and decision.action != 'hold' else ''
        if not risk_result['passed']:
            status = f'BLOCKED ({risk_result[\"reason\"]})'
        elif decision.action == 'hold':
            status = 'HOLD'

        print(f'[{ticker}/{strategy.name.upper()}] {decision.action.upper()} conf={decision.confidence:.2f} -> {status}')
        if decision.action not in ('hold',) and risk_result['passed']:
            if decision.action == 'sell_to_close':
                print(f'  WOULD CLOSE: {decision.close_symbol}')
            else:
                print(f'  WOULD ORDER: {decision.action} strike={decision.strike} exp={decision.expiration} qty={decision.quantity} limit={decision.limit_price}')
        print(f'  reasoning: {decision.reasoning[:120]}')
        print()
" 2>&1
```

Replace `PASTE_DECISIONS_HERE` with the merged JSON dict from Step 2.

Log every result in **## Simulated Orders**.

---

## Step 4 — Write the session log

After Step 3, append a closing summary to the log file:

```powershell
"" >> $logfile
"## Session Complete" >> $logfile
"$(Get-Date -Format 'HH:mm') — dry run finished" >> $logfile
"Simulated orders: X  |  Holds: Y  |  Risk blocks: Z" >> $logfile
"" >> $logfile
"## Open Issues" >> $logfile
"- List anything that must be actioned before next live session" >> $logfile
```

Then print the log path so it's visible:

```powershell
Write-Output "Session log: $logfile"
Get-Content $logfile
```

---

## Decision checklist (same as live)

**For each symbol:**
- [ ] Macro environment: VIXY level, SPY trend
- [ ] Symbol trend vs. sector (leading or lagging SOXX/SMH?)
- [ ] Near-term earnings or events?

**For each strategy within the symbol:**
- [ ] Current trend direction and strength (daily bars)
- [ ] Intraday confirmation or divergence (5-min bars, short/medium only)
- [ ] Open positions and their P&L direction?
- [ ] Options chain: reasonable IV, tight bid/ask?
- [ ] Most relevant news items?
- [ ] Can I reach minimum confidence? If not → hold
- [ ] If buying: strike and expiry? (aim for delta 0.40–0.55)
- [ ] If buying: market or limit? (limit when spread > $0.10, set at mid)
- [ ] After-hours caveat: is N/A chain genuinely stale, or is there no liquidity?
