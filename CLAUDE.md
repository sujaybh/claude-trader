# investor-claude

Semi-automated multi-symbol options trading system. Sessions are run manually twice daily (market open ~9:31 AM ET, close ~3:50 PM ET) by invoking a Claude Code instance and following `CLAUDE_TRADER.md`. Claude makes buy/sell decisions across a universe of 17 semiconductor tickers. Three independent strategies run per symbol per session: SHORT (1-3 DTE), MEDIUM (4-14 DTE), LONG (15-45 DTE). Decisions are parallelized — one Claude subagent is spawned per ticker, each receiving its own isolated context.

## Running a session (primary workflow)

Open Claude Code (Pro subscription required) in this directory and run the pipeline described in `CLAUDE_TRADER.md`. It has three steps:

1. **Fetch data** — run the Step 1 script to pull market snapshots, options chains, and news for all active symbols
2. **Make decisions** — spawn one subagent per ticker in parallel; each returns a JSON decision dict
3. **Execute** — paste merged decisions into the Step 3 script and run it; orders go to Alpaca paper/live

Sessions take ~10–15 minutes end-to-end. Run at open (~9:31 AM ET) and close (~3:50 PM ET) on weekdays.

## Your role

You are the decision-making engine and operator of this trading system. Each session you:
- Follow `CLAUDE_TRADER.md` step-by-step to fetch data, analyze, and execute trades
- Inspect the trade journal after execution (`journal/logs/trades_YYYY-MM-DD.jsonl`)
- Investigate and fix errors that show up in logs
- Adjust risk parameters in `.env` if needed

## Legacy scheduler (not used for live trading)

`main.py` is an APScheduler that would fire `run_session()` automatically at 9:31 AM and 3:50 PM ET using a local Ollama LLM. It remains in the codebase for reference but is **not used** — Claude Code (Pro) has replaced Ollama as the decision engine. Do not run `main.py` for live trading.

## Project layout

```
config.py           env-driven config (reads .env)
main.py             APScheduler — runs run_session() at open/close
universe/
  config.py         UniverseSymbol dataclass + UNIVERSE list (12 symbols)
strategies/
  config.py         SHORT / MEDIUM / LONG strategy definitions (DTE, thresholds, limits)
state/
  portfolio.py      PortfolioState, PositionRecord, DecisionRecord — persistent state
  portfolio.json    live state file (positions + decision history + per-symbol/strategy stats)
data/
  market.py         per-symbol bars + VIXY (VIX proxy) via Alpaca data API
  news.py           recent headlines via Alpaca News API (symbol-filtered)
  options.py        options chain snapshots + greeks (per-symbol expiry schedule + pct strike radius)
llm/
  client.py         POST /v1/chat/completions to local LLM (Ollama)
  context.py        builds strategy-aware prompt (different detail levels per strategy)
  prompts.py        BASE_SYSTEM_PROMPT + per-strategy addenda + TradeDecision pydantic model
trading/
  executor.py       finds OCC contract, places order via Alpaca
  positions.py      queries open options positions
  risk.py           pre-trade guardrails (confidence, VIX, cost, no doubling, strategy isolation, portfolio caps)
journal/
  logger.py         append-only JSONL at journal/logs/trades_YYYY-MM-DD.jsonl
test_internal.py    unit tests for all non-API components (69 tests)
test_expansion.py   unit tests for multi-symbol universe expansion (101 tests)
```

## Environment variables (see .env)

| Variable | Default | Purpose |
|---|---|---|
| `ALPACA_API_KEY` | required | Alpaca trading + data + news |
| `ALPACA_SECRET_KEY` | required | Alpaca auth |
| `PAPER_TRADING` | `true` | Use paper API; set `false` for live |
| `LLM_HOST` | `localhost` | Local LLM host (use Tailscale/VPN IP if on separate machine) |
| `LLM_PORT` | `11434` | Local LLM port (Ollama default) |
| `LLM_MODEL` | `qwen3.5-latest` | Model name passed to /v1/chat/completions |
| `MAX_POSITION_VALUE` | `15000` | Max USD per new options position (global fallback) |
| `MAX_CONTRACTS_PER_TRADE` | `10` | Hard cap on contracts per order (global fallback) |
| `MIN_CONFIDENCE` | `0.60` | LLM confidence gate fallback — strategies override this |
| `MAX_VIX` | `30` | Block new entries above this VIXY level |
| `MAX_TOTAL_POSITIONS` | `20` | Hard cap on total open positions across all symbols |
| `MAX_POSITIONS_PER_SYMBOL` | `4` | Hard cap on open positions for any single underlying |
| `TRADE_UNIVERSE` | `` | Comma-separated ticker subset (empty = all enabled in universe/config.py) |

## Symbol universe

Defined in `universe/config.py`. Each `UniverseSymbol` carries:
- `expiry_schedule` — `"mwf"` (Mon/Wed/Fri, SPY/QQQ-style) or `"weekly"` (Fridays only, individual stocks)
- `strike_radius_pct` — percentage of underlying price used to scope the options chain (e.g. `0.020` = ±2%)
- `sector_etfs` / `peers` — used to build news query and LONG strategy macro context
- `skip_strategies` — strategies disabled for this symbol (all individual stocks skip `"short"` to avoid illiquid 1-DTE chains)
- `enabled` — toggle without removing from the list

Default universe (17 symbols):
- **SPY** — `mwf` schedule, all strategies
- **SOXX, SMH** — sector ETFs, `weekly`, medium+long only
- **NVDA, AMD, AVGO, TSM, QCOM, MU, AMAT, LRCX, INTC** — individual semis, `weekly`, medium+long only
- **MRVL, ARM, KLAC, CDNS, ON** — additional semis added 2026-05-28, `weekly`, medium+long only

Use `TRADE_UNIVERSE=SPY,NVDA` in `.env` to activate a subset without editing Python.

## Three-strategy architecture

Each session runs all three strategies per symbol sequentially (SHORT → MEDIUM → LONG). Each strategy gets its own:
- Options chain (scoped to its DTE range and the symbol's `strike_radius_pct` and `expiry_schedule`)
- LLM context (only shows its own positions and decision history for that symbol)
- System prompt (strategy-specific rules + live per-symbol track record)
- Risk parameters (confidence threshold, max contracts, max open positions)

### Strategy parameters

| Strategy | DTE range | Confidence | Max contracts | Max positions |
|---|---|---|---|---|
| `short` | 1–3 DTE | 0.72 | 3 | 1 |
| `medium` | 4–14 DTE | 0.60 | 8 | 2 |
| `long` | 15–45 DTE | 0.55 | 5 | 2 |

Strike radius is per-symbol percentage, not per-strategy absolute. See `universe/config.py`.

### Context differences per strategy

- **short**: today's bar only, last 8 intraday bars, last 6 news items — pure momentum
- **medium**: 5-day daily bars + last 12 intraday bars, last 12 news items — balanced
- **long**: 5-day daily bars only (no intraday noise), macro-tagged news filtered to include the symbol's sector ETFs and peers — thesis-driven

## Trade decision flow

```
fetch news ONCE for full universe (union of all tickers + peers + sector ETFs, limit=50)
↓
for each active symbol in UNIVERSE:
  fetch market snapshot (symbol-specific bars + VIXY)
  filter shared news pool → symbol_news (this symbol + its sector ETFs + peers + SPY/QQQ)
  ↓
  [spawned as a parallel Claude subagent, one per ticker]
  for each strategy (short → medium → long):
    skip if strategy.name in symbol.skip_strategies
    options chain scoped to strategy DTE range + symbol expiry schedule + symbol strike_radius_pct
    strategy_positions = state.get_positions(symbol, strategy.name)   ← isolated by symbol+strategy
    user_prompt = build_context(...)   ← strategy-aware, shows only own positions for this symbol
    system_prompt = build_system_prompt(...)   ← strategy rules + per-symbol track record
    Claude subagent → JSON TradeDecision (decision.underlying stamped by orchestrator)
  [subagent returns {symbol/strategy: decision} dict]
↓
merge all subagent decision dicts → DECISIONS
for each symbol/strategy in DECISIONS:
  risk.check(decision, market, strategy_positions, strategy, portfolio_state=state)
  execute_decision() → Alpaca order
  state.add_position() / state.close_position()
  state.save()   ← after each strategy (crash safety)
```

## LLM actions

The LLM returns one of four actions per session, per symbol, per strategy:
- `buy_call` — bullish directional trade
- `buy_put` — bearish directional trade
- `sell_to_close` — closes an existing position by OCC symbol
- `hold` — no action

## Nightmare scenario prevention

A strategy can only `sell_to_close` positions that appear in **its own** position list for **that symbol**. The risk checker enforces this structurally — if `close_symbol` is not in `strategy_positions`, the trade is blocked regardless of what the LLM decided. The LLM context also never shows other strategies' or other symbols' positions, so cross-contamination is prevented at both the prompt and enforcement layers.

## Persistent state

State lives in `state/portfolio.json`. Keys in `decision_history` and `stats` are compound: `"{symbol}:{strategy}"` (e.g. `"NVDA:medium"`). On load, old bare strategy keys are automatically migrated to `"SPY:{strategy}"`.

State contains:
- `positions` — open positions with `symbol`, `strategy`, OCC symbol, entry price, reasoning
- `decision_history` — last 10 decisions per `"{symbol}:{strategy}"` key (shown to LLM for coherence)
- `stats` — per-`"{symbol}:{strategy}"` realized P&L, trade count, win rate (shown in system prompt)

At each session start, `reconcile_state()` syncs against Alpaca:
- Positions in state but gone from Alpaca → marked `expired_or_external`
- Positions in Alpaca but not in state → added as `strategy="unknown"`

To inspect current state:
```bash
python3 -c "import json; d=json.load(open('state/portfolio.json')); print(json.dumps(d, indent=2))"
```

## Checking trade history

```bash
cat journal/logs/trades_$(date +%Y-%m-%d).jsonl | python3 -m json.tool
```

Or to see just LLM decisions:
```bash
grep '"event": "llm_decision"' journal/logs/trades_*.jsonl
```

Or to see just orders placed:
```bash
grep '"event": "order_placed"' journal/logs/trades_*.jsonl
```

## Running tests

```bash
python test_internal.py    # 69 tests — core logic
python test_expansion.py   # 101 tests — multi-symbol universe expansion
```

Both suites require no API calls.

## Decision engine

Claude Code (Pro subscription) is the decision engine. A human opens Claude Code in this directory, reads `CLAUDE_TRADER.md`, and runs the three-step pipeline manually at each session. No LLM API calls are made — the reasoning happens inside the Claude Code session itself via spawned subagents. `llm/client.py` (Ollama HTTP client) remains in the codebase for reference only.

## Risk guardrails (trading/risk.py)

Applied per symbol+strategy using strategy-specific thresholds:

1. Confidence below strategy's `confidence_threshold` → hold
2. VIXY above `MAX_VIX` → block new entries (sell_to_close still allowed)
3. Quantity above strategy's `max_contracts` → block
4. Existing position in same direction within this strategy+symbol (call/call or put/put) → block
5. Strategy already at `max_open_positions` for this symbol → block
6. Total open positions across all symbols ≥ `MAX_TOTAL_POSITIONS` → block
7. Open positions for this symbol ≥ `MAX_POSITIONS_PER_SYMBOL` → block
8. Estimated position cost above `MAX_POSITION_VALUE` → block
9. `sell_to_close` with OCC symbol not in **this strategy's** positions for **this symbol** → block

## Important notes

- Always `PAPER_TRADING=true` until you've verified the system end-to-end
- `LLM_HOST` must point to the machine running Ollama (e.g. Tailscale IP like `100.64.0.x`)
- Alpaca options trading must be enabled on your account (separate from equities)
- SPY options expire Mon/Wed/Fri; individual stock options use Fridays only — controlled by `expiry_schedule` on each `UniverseSymbol`
- Orders are tagged `client_order_id=investor-{strategy}-{action}-{timestamp}` for provenance
- Use `TRADE_UNIVERSE=SPY` to run single-symbol mode during bring-up or debugging

## Picking the right models for workflows and subagents

Rankings, higher = better. Cost reflects what I actually pay (OpenAI has really generous
limits), not list price. Intelligence is how hard a problem you can hand the model
unsupervised. Taste covers UI/UX, code quality, API design, and copy.

| model    | cost | intelligence | taste |
|----------|------|--------------|-------|
| gpt-5.5  | 9    | 8            | 5     |
| sonnet-5 | 5    | 5            | 7     |
| opus-4.8 | 4    | 7            | 8     |
| fable-5  | 2    | 9            | 9     |

How to apply:
- These are defaults, not limits. You have standing permission to override them: if a cheaper model's output doesn't meet the bar, rerun or redo the work with a smarter model without asking. Judge the output, not the price tag. Escalating costs less than shipping mediocre work.
- Cost is a tie-breaker only; when axes conflict for anything that ships, intelligence > taste > cost.
- Bulk/mechanical work (clear-spec implementation, data analysis, migrations): gpt-5.5 — it's effectively free.
- Anything user-facing (UI, copy, API design) needs taste ≥ 7.
- Reviews of plans/implementations: fable-5 or opus-4.8, optionally gpt-5.5 as an extra independent perspective.
- Never use Haiku.
- Mechanics: gpt-5.5 is only reachable through the Codex CLI — `codex exec` / `codex review` (my ~/.codex/config.toml defaults to gpt-5.5). Use the codex-implementation, codex-review, and codex-computer-use skills; for work they don't cover (investigation, data analysis), run `codex exec -s read-only` directly with a self-contained prompt.
- Claude models (sonnet-5, opus-4.8, fable-5) run via the Agent/Workflow model parameter.

Using gpt-5.5 inside workflows and subagents (the model parameter only takes Claude models, so use a wrapper):
- codex is installed inside WSL (Ubuntu, via nvm) — it is not on the native Windows PATH. Never call `codex` directly from PowerShell/Git Bash; always go through WSL.
- Don't invoke codex as a one-line `wsl bash -lc '...'` string. The PowerShell → wsl.exe → bash hop mangles quoting once the command has nested quotes and a path with spaces in it (this project's own path, `.../Sujay Bhilegaonkar/...`, triggers it) — it fails intermittently with a bare `No such file or directory (os error 2)` that has nothing to do with codex itself.
- Reliable pattern: write the command to a throwaway `.sh` file under the Windows-mounted project path, then run `wsl bash "/mnt/c/<windows-path-no-drive-colon>/scratch.sh"`. Delete the scratch file after. The script should:
  1. `source "$HOME/.profile"` first — this is what puts `node`/`codex` on PATH in a non-interactive shell (see below).
  2. Call codex like: `codex exec -s read-only -C "/mnt/c/<windows-path-no-drive-colon>" "<self-contained prompt>" < /dev/null`
     - Always redirect `< /dev/null`. Without it, codex checks whether stdin is piped and may block waiting to append it to the prompt — this looks like a hang but isn't.
     - Always pass `-C "/mnt/c/..."` pointing at the actual project directory. WSL's default cwd is the Linux home dir, not the Windows project folder, and codex's workdir affects what it can read/write.
     - Use `-s read-only` for investigation/analysis; use `-s workspace-write` if the task needs to edit files in that directory.
- Real model calls take 20-60s. Give the Bash call a timeout of at least 60000ms (or run it in the background) — don't treat 10-20s of silence as a hang and kill it.
- Why `.profile` and not `.bashrc`: `~/.bashrc` bails out early for non-interactive shells (`case $- in *i*) ;; *) return;; esac`), so nvm's PATH setup there never runs for scripted calls. `~/.profile` has no such guard and is sourced by login shells regardless of interactivity, so nvm's PATH export was added there instead (`export PATH="$HOME/.nvm/versions/node/v22.23.1/bin:$PATH"`). If node is ever upgraded via nvm, that line needs the version bumped too.
- Spawn a thin Claude wrapper agent with `model: 'sonnet', effort: 'low'` whose prompt instructs it to: write a self-contained codex prompt (no references to context the wrapper doesn't have), run it via the script pattern above, and return codex's final answer verbatim to the caller.
