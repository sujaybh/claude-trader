# Handoff — investor-claude

**Date:** 2026-05-25 (Memorial Day — market closed)
**Session work:** Built and validated the full 3-strategy architecture. System is production-ready for paper trading.

---

## What was built this session

Starting point was a single-strategy MVP. This session delivered:

1. **Three-strategy architecture** (`strategies/config.py`) — SHORT (1-3 DTE), MEDIUM (4-14 DTE), LONG (15-45 DTE), each with independent DTE windows, confidence thresholds, contract limits, and position caps
2. **Persistent portfolio state** (`state/portfolio.py`, `state/portfolio.json`) — tracks open positions with strategy tag, decision history (last 10 per strategy), and per-strategy P&L stats; state is synced against Alpaca at each session start via `reconcile_state()`
3. **Strategy-isolated context** (`llm/context.py`) — each strategy only sees its own positions and decisions; SHORT gets intraday-focused view, MEDIUM gets 5-day + intraday, LONG gets daily bars + macro news only
4. **Per-strategy system prompts** (`llm/prompts.py`) — `build_system_prompt()` injects strategy rules + live track record into each LLM call
5. **Nightmare scenario prevention** (`trading/risk.py`) — `sell_to_close` is structurally blocked from touching positions not owned by the calling strategy; enforced at the risk layer, not just the prompt
6. **Full `main.py` rewrite** — `run_session()` loops SHORT → MEDIUM → LONG, fetches strategy-scoped options chain, runs independent LLM call + risk check + execution per strategy, saves state after each (crash-safe)
7. **CLAUDE_TRADER.md** — primary session runbook for Claude Code: step-by-step data gathering, embedded trading rules, decision checklist, and copy-paste execution script

### Bug fixes made
- `trading/executor.py`: `GetOptionContractsRequest` strike fields must be strings → `str(strike ± 0.5)`
- `trading/executor.py`: `get_option_contracts()` returns `OptionContractsResponse` object, not an iterable → `resp.option_contracts if hasattr(resp, 'option_contracts') else list(resp)`
- `llm/client.py`: `"think": False` added to Ollama payload to disable qwen3.5 extended reasoning (was causing 3+ min timeouts); timeout raised to 300s
- `llm/client.py`: proper error body extraction from failed LLM responses
- `llm/context.py` + `trading/risk.py`: `isinstance(pos, PositionRecord)` instead of `hasattr()` — MagicMock auto-creates all attributes, so the hasattr check was always True in tests
- `.env`: `LLM_HOST=100.64.0.6` was missing — system was defaulting to localhost which had no GPU memory (OOM 500 errors)

---

## Current live state

**Open positions:**
| Strategy | Symbol | Qty | Entry | Expires | Action | Confidence |
|----------|--------|-----|-------|---------|--------|------------|
| medium | SPY260529C00747000 | 2 | $4.55 | 2026-05-29 | buy_call | 0.71 |

**Decision history:** 2 decisions recorded per strategy today (both mock pipeline runs).

**Stats:** No completed trades yet (position still open). All realized P&L at $0.

**Thesis for open MEDIUM position:**
3-day recovery uptrend 733→745 (+12 pts), Mag-7 bear market over (Tom Lee), SpaceX IPO sentiment catalyst. VIXY 25.46 — elevated but below 30 block. IV ~16% — options relatively cheap. Strike 747 (delta 0.47) near-ATM. Expires Thursday May 29.

---

## Test suite

**69 tests, all passing** (`python test_internal.py`).
Covers: config, OCC parsing, LLM JSON extraction, risk logic (including strategy isolation + nightmare scenario), context building (all 3 strategy variants), journal, end-to-end pipeline.

`test_live.py` — 55/57 passing last verified run. Two sporadic failures on bearish signal test and full pipeline test (ReadTimeout — cleared by the 300s timeout in `llm/client.py`, but not re-verified post-fix).

---

## Known issues / watch list

**Ollama status (legacy scheduler only):** Only relevant if running `main.py`. Verify with:
```bash
curl http://100.64.0.6:11434/v1/models
```
Primary sessions use Claude Code + `CLAUDE_TRADER.md` — Ollama not required for those.

**LONG strategy options chain:** Jun 10 expiry consistently returning no ATM data (N/A). LONG has held every session as a result. Check whether Alpaca has Jun 10 SPY options available, or whether the strike_radius=10.0 is too tight for that expiry's chain depth. Quick test:
```python
from config import Config
from data.options import fetch_options_context
cfg = Config.from_env()
ctx = fetch_options_context(cfg, 745.0, dte_min=15, dte_max=45, strike_radius=10.0)
print(ctx.atm_call, ctx.atm_put)
```

**`last_updated` field in state:** Currently being set to `datetime.now(ET).isoformat()` in `run_session()` but `PortfolioState.empty()` initializes it to `""`. Not a bug, just cosmetically empty until a real session runs.

---

## Next steps (prioritized)

1. **Run the first real session** — market reopens Tuesday May 27 at 9:31 AM ET. Start `main.py` Monday night or early Tuesday. The MEDIUM call expires May 29, so the close session on May 27 or 28 should evaluate whether to hold or take profit.
   ```bash
   python main.py
   ```

2. **Monitor the MEDIUM position** — SPY260529C00747000, 2 contracts at $4.55. Expires Thursday. At the close session each day, run CLAUDE_TRADER.md to decide whether to hold or close.

3. **Fix LONG options chain** — investigate why Jun 10 expiry returns no ATM data. If it's a strike_radius issue, bump to 15.0 in `strategies/config.py`. If Alpaca genuinely doesn't have that expiry yet, the hold behavior is correct.

4. **Verify test_live.py fully green** — re-run now that `"think": False` and 300s timeout are in place:
   ```bash
   python test_live.py
   ```

5. **Consider adding unrealized P&L to context** — currently `_fmt_position()` shows entry price but not current value. The reconciler has Alpaca position data with `unrealized_pl` — passing this into the context would let the LLM make better close decisions (currently it has to infer P&L from price movement).

---

## Key files quick reference

| File | Purpose |
|------|---------|
| `main.py` | Entry point — APScheduler fires `run_session()` at 9:31 and 15:50 ET |
| `strategies/config.py` | SHORT/MEDIUM/LONG parameters |
| `state/portfolio.json` | Live state — positions, decisions, stats |
| `state/portfolio.py` | State management — PortfolioState, reconcile_state() |
| `llm/context.py` | Builds per-strategy prompt from market data |
| `llm/prompts.py` | BASE_SYSTEM_PROMPT + strategy addenda + TradeDecision schema |
| `trading/risk.py` | 7-check pre-trade guardrails including strategy isolation |
| `trading/executor.py` | Finds OCC contract + submits Alpaca order |
| `.env` | API keys + LLM host (LLM_HOST=100.64.0.6 — do not lose this) |
| `CLAUDE_TRADER.md` | Claude-as-LLM runbook for when Ollama is down |
| `CLAUDE.md` | Full operator reference |

---

## Config snapshot

```
LLM:           qwen3.5:latest @ 100.64.0.6:11434
Alpaca:        paper trading = True
Max position:  $5,000 per trade
Max contracts: 5 (global); 2/5/3 per SHORT/MEDIUM/LONG
Min confidence: 0.65 (global); 0.78/0.65/0.60 per strategy
Max VIXY:      30
```
