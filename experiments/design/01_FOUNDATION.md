# Foundation — Shared Infrastructure Spec

Build these seven components in order. Nothing else in the experiment works without them.
All files live in `experiments/`. Reuse existing repo modules (`config.py`, `data/market.py`,
`data/options.py`, `data/news.py`) for API access — do not duplicate Alpaca client code.

All scripts must run from the repo root (`python experiments/foo.py ...`). Add this to the
top of every script so imports of repo modules work when run from anywhere:

```python
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
```
(Adjust the number of `dirname` calls so the repo root lands on `sys.path`. Verify by importing `config`.)

---

## 1. `freeze_snapshot.py` — the shared market snapshot

**Purpose:** every session starts by freezing the market to a JSON file. Every arm reads
this file and only this file. This is what makes arms comparable.

**Usage:** `python experiments/freeze_snapshot.py open` or `... close`

**Output file:** `experiments/snapshots/{YYYY-MM-DD}_{open|close}.json`

**Behavior:** for every enabled symbol in `universe/config.py` (ignore TRADE_UNIVERSE —
the snapshot always covers the FULL universe even though Arm 0 trades a subset), fetch
market snapshot, options chains for medium (4–14 DTE) and long (15–45 DTE) ranges
(short only for SPY), and news. Reuse `fetch_market_snapshot`, `fetch_options_context`,
`fetch_news` exactly as `step1.py` does. News is fetched once for the whole universe.

**Schema (field names exact):**

```json
{
  "ts": "2026-07-07T09:31:12-04:00",
  "date": "2026-07-07",
  "session": "open",
  "vixy": 21.23,
  "tickers": {
    "SPY": {
      "price": 744.12,
      "change_pct": -0.11,
      "daily_bars": [{"date": "2026-07-01", "open": 0, "high": 0, "low": 0, "close": 0, "volume": 0}],
      "intraday_bars": [{"ts": "...", "open": 0, "high": 0, "low": 0, "close": 0, "volume": 0}],
      "chains": {
        "medium": {
          "expiration": "2026-07-13",
          "dte": 6,
          "contracts": [
            {"occ": "SPY260713C00745000", "type": "call", "strike": 745.0,
             "bid": 5.10, "ask": 5.25, "mid": 5.175, "iv": 0.18, "delta": 0.52,
             "gamma": 0.01, "theta": -0.45, "vega": 0.30, "open_interest": 1200}
          ]
        },
        "long": { "...same shape..." }
      },
      "news": [{"ts": "...", "headline": "...", "symbols": ["SPY"]}]
    }
  }
}
```

Notes:
- `mid` = (bid+ask)/2 computed at freeze time. If bid or ask is missing/zero, still include
  the contract but set `mid` to null — downstream code treats null-mid as untradeable.
- If a chain fetch fails for a ticker, write `"chains": {}` for it and keep going. Never
  crash the freeze because one ticker failed.
- Print a one-line summary per ticker while running.

**Acceptance test:** run it after hours; the file exists; `python -c "import json; d=json.load(open('<file>')); print(len(d['tickers']))"` prints 17.

---

## 2. `pricing.py` — Black-Scholes marking and settlement

**Purpose:** virtual books need daily marks and expiry settlement without any API.

Hand-rolled Black-Scholes using `math.erf` (no scipy):

```python
import math

def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

def bs_price(option_type: str, S: float, K: float, T_years: float,
             iv: float, r: float = 0.04) -> float:
    """European BS price. option_type is 'call' or 'put'. Returns intrinsic if T<=0 or iv<=0."""
    if T_years <= 0 or iv <= 0:
        return max(0.0, S - K) if option_type == 'call' else max(0.0, K - S)
    d1 = (math.log(S / K) + (r + 0.5 * iv * iv) * T_years) / (iv * math.sqrt(T_years))
    d2 = d1 - iv * math.sqrt(T_years)
    if option_type == 'call':
        return S * norm_cdf(d1) - K * math.exp(-r * T_years) * norm_cdf(d2)
    return K * math.exp(-r * T_years) * norm_cdf(-d2) - S * norm_cdf(-d1)
```

Public functions (exact signatures):

- `mark_contract(occ: str, snapshot: dict) -> float | None` — if the OCC symbol appears in
  any chain in the snapshot with a non-null mid, return that mid (market mark beats model
  mark). Otherwise parse the OCC (reuse `_parse_occ` from `data/options.py`), get spot from
  `snapshot['tickers'][ticker]['price']`, estimate IV as the nearest-strike same-type
  contract's IV in the closest chain (fall back to 0.30 if none), compute T from expiry
  date vs `snapshot['date']`, and return `bs_price(...)`.
- `settle_expired(occ: str, snapshot: dict) -> float` — intrinsic value at expiry:
  `max(0, S-K)` for calls, `max(0, K-S)` for puts, using current spot.
- `expected_move_pct(ticker: str, snapshot: dict, chain: str = 'medium') -> float | None` —
  ATM straddle price ÷ spot. Find the strike closest to spot; add call mid + put mid at that
  strike; divide by spot. Return null if either side missing. **This number goes into every
  LLM prompt** ("market expects ±X% by expiry").

OCC parsing reminder: `SPY260713C00745000` = ticker `SPY`, expiry `2026-07-13`, type call,
strike `745.000` (last 8 digits ÷ 1000).

**Acceptance test:** `bs_price('call', 100, 100, 0.25, 0.20)` returns ≈ 4.61.

---

## 3. `fills.py` — simulated fill rules

**Purpose:** one honest, conservative fill model for all virtual arms.

```python
TRADEABLE_MAX_SPREAD_PCT = 0.12   # spread / mid must be <= 12%
TRADEABLE_MIN_BID = 0.20

def is_tradeable(contract: dict) -> tuple[bool, str]:
    """contract is a dict from the snapshot chain. Returns (ok, reason)."""

def fill_price(contract: dict, side: str) -> float:
    """side is 'buy' or 'sell'.
    buy  -> mid + 0.25 * (ask - bid)   (pay a quarter of the spread)
    sell -> mid - 0.25 * (ask - bid)
    Round to cents."""
```

`is_tradeable` returns False when: mid is null, bid < 0.20, or (ask-bid)/mid > 0.12.
Every rejected order must still be logged as a decision with `action: "rejected"` and the reason.

**Acceptance test:** contract with bid 1.00 / ask 1.10 → buy fill 1.08, sell fill 1.02
(mid 1.05, quarter-spread 0.025, rounded).

---

## 4. `ledger.py` — the virtual book

**Purpose:** every arm's portfolio state. One JSON file per arm at
`experiments/arms/{arm}/ledger.json`.

**Schema:**

```json
{
  "arm": "arm2",
  "cash": 100000.0,
  "positions": [
    {"id": "arm2-20260707-SPY-1", "occ": "SPY260713C00745000", "ticker": "SPY",
     "type": "call", "strike": 745.0, "expiry": "2026-07-13",
     "qty": 2, "entry_price": 5.18, "entry_date": "2026-07-07",
     "mark": 5.02, "mark_date": "2026-07-08",
     "decision_file": "2026-07-07_open_SPY.json"}
  ],
  "closed": [
    {"...all position fields...", "exit_price": 6.90, "exit_date": "2026-07-10",
     "exit_reason": "take_profit", "pnl": 344.0}
  ],
  "equity_curve": [{"date": "2026-07-07", "equity": 100000.0}]
}
```

Public API (a class or module functions — implementer's choice, but signatures exact):

- `load(arm: str) -> dict` / `save(arm: str, ledger: dict)` — create with $100k cash if missing.
- `open_position(ledger, contract, qty, fill, date, decision_file) -> dict` — deducts
  `fill * 100 * qty` from cash, appends position, returns it. **Refuses** (returns None,
  prints why) if: already 2 open positions, or cost > $5,000, or cost > cash.
- `close_position(ledger, position_id, fill, date, reason)` — adds `fill * 100 * qty` to
  cash, moves position to `closed` with `pnl = (exit - entry) * 100 * qty`.
- `mark_all(ledger, snapshot)` — updates every position's `mark` via `pricing.mark_contract`,
  appends `{date, equity}` to equity_curve where
  `equity = cash + sum(mark * 100 * qty)`. One equity point per date (overwrite same-date).
- `exit_reason` values (exact strings): `"stop_loss"`, `"take_profit"`, `"dte_exit"`,
  `"expired"`, `"decision"`.

**Acceptance test:** script `python experiments/ledger.py --selftest` runs an
open→mark→close cycle on a fake contract and prints PASS.

---

## 5. `fast_clock.py` — code-only position management

**Purpose:** the midday and pre-close guardian for ALL virtual books. Never calls an LLM.

**Usage:** `python experiments/fast_clock.py [--snapshot <path>]` — default: most recent
snapshot file; if the latest snapshot is older than 4 hours during market hours, print a
warning but proceed.

**Algorithm, per arm ledger (all of arm1, arm2, arm7, arm8, arm9, arm10 — NOT arm0):**
1. `mark_all(ledger, snapshot)`
2. For each open position:
   - if today >= expiry: close at `settle_expired`, reason `"expired"`
   - elif DTE <= 1: close at sell fill of current mark (build a synthetic contract with
     bid/ask = mark ∓ 2%), reason `"dte_exit"`
   - elif mark <= entry * 0.70: close, reason `"stop_loss"`
   - elif mark >= entry * 1.40: close, reason `"take_profit"`
3. Save ledger. Print a per-arm summary table (ASCII only).

**Acceptance test:** seed a fake ledger with a position marked at -35%; run fast_clock
with a snapshot; position is closed with reason stop_loss.

---

## 6. `screener.py` — the opportunity funnel

**Purpose:** rank all 17 tickers by "interestingness" so LLM arms reason over the top few
instead of everything. This is what makes the league cheap and scalable.

**Usage:** `python experiments/screener.py --snapshot <path> [--top 5]`
**Output:** `experiments/snapshots/{date}_{session}_screen.json` AND a printed ASCII table.

**Features per ticker (compute from snapshot only — no API calls):**
- `rs_5d`: (ticker 5-day return) − (its first sector ETF's 5-day return; SPY for ETFs).
  5-day return = (last daily close − first daily close) / first, using `daily_bars`.
- `abs_move`: abs(change_pct)
- `spread_q`: ATM medium-chain spread ÷ mid (lower is better). Null chains → 999.
- `iv_kink`: (medium-chain ATM IV) − (long-chain ATM IV). Large positive = event between
  the two expiries.
- `news_n`: count of news items mentioning the ticker itself.
- `expected_move`: from `pricing.expected_move_pct`.

**Score** = `2.0*abs(rs_5d) + 1.0*abs_move + 3.0*max(0, iv_kink*10) + 0.3*news_n − 5.0*min(spread_q, 1.0)`

Output JSON: `{"date":..., "session":..., "rows": [{"ticker":..., all features..., "score":..., "rank": 1}]}`
sorted by score descending. All 17 rows included; consumers take the top N.

**Acceptance test:** runs on a frozen snapshot; prints 17 rows; SPY spread_q < 0.05 on a
normal day.

---

## 7. `scoreboard.py` + `calendar.json`

**`scoreboard.py`** — Usage: `python experiments/scoreboard.py`. Reads every
`experiments/arms/*/ledger.json`, writes `experiments/SCOREBOARD.md`:

- One row per arm: closed trades, wins, win%, expectancy ($/trade), total realized P&L,
  current equity, max drawdown %, open positions.
- Max drawdown = max peak-to-trough decline of `equity_curve`.
- Below the table: last 10 closed trades across all arms (date, arm, occ, pnl, exit_reason).
- Arm 8 extra: if `experiments/arms/arm8/beliefs.json` exists, report Brier score of
  settled beliefs (see ARM8 spec).

**`calendar.json`** — manually maintained; seed it now with placeholder structure:

```json
{
  "earnings": {"NVDA": "2026-08-26", "MU": "2026-09-22", "AVGO": "2026-09-04"},
  "macro": [
    {"date": "2026-07-15", "event": "CPI"},
    {"date": "2026-07-28", "event": "FOMC"},
    {"date": "2026-08-07", "event": "NFP"}
  ]
}
```

(Real dates get filled in during weekend sessions — the implementing model should NOT
invent dates; leave the seed sparse.)

Helper module `events.py` (in `experiments/`):
- `days_to_event(ticker: str, date: str, calendar: dict) -> tuple[int, str] | None` —
  smallest number of days to this ticker's earnings or any macro event; returns (days, name).
- `in_window(ticker, date, calendar, pre=5, post=2) -> bool` — True if date is within
  [event−5, event+2] of any relevant event.
- `iv_kink_alert(screen_row: dict) -> bool` — True if `iv_kink > 0.10` (automatic event
  detector when the calendar is missing a date).

**Acceptance test:** scoreboard runs with empty ledgers and produces a table of zeros
without crashing.

---

## Done criteria for the foundation

Run this sequence end-to-end after hours:
1. `python experiments/freeze_snapshot.py close`
2. `python experiments/screener.py --snapshot <the file> --top 5`
3. `python experiments/ledger.py --selftest`
4. `python experiments/fast_clock.py`
5. `python experiments/scoreboard.py`

All five succeed → foundation is done → proceed to `ARM1_COINFLIP.md`.
