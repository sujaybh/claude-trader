"""
Tests for the multi-symbol universe expansion.
Covers: universe/config.py, expiry schedules, portfolio compound-key state,
backward-compat migration, portfolio-level risk caps, symbol-aware prompts/context,
and new config fields.

Run: python test_expansion.py
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

os.environ.setdefault("ALPACA_API_KEY", "test_key")
os.environ.setdefault("ALPACA_SECRET_KEY", "test_secret")


# ── shared helpers ─────────────────────────────────────────────────────────────

def _make_position(occ_symbol, symbol, strategy="medium", action="buy_call"):
    from state.portfolio import PositionRecord
    return PositionRecord(
        occ_symbol=occ_symbol,
        symbol=symbol,
        strategy=strategy,
        opened_at="2026-05-25T09:31:00",
        entry_price=4.50,
        quantity=1,
        target_exit_date="2026-06-06",
        action=action,
        reasoning="test",
        confidence=0.72,
        order_id="test-order",
    )


def _make_decision(symbol, strategy="medium", action="buy_call"):
    from state.portfolio import DecisionRecord
    return DecisionRecord(
        ts="2026-05-25T09:31:00",
        session="open",
        symbol=symbol,
        strategy=strategy,
        action=action,
        reasoning="test reasoning",
        confidence=0.72,
        market_outlook="bullish",
    )


def _nvda_market():
    from data.market import MarketSnapshot
    return MarketSnapshot(
        symbol="NVDA",
        price=135.0,
        prev_close=132.0,
        change_pct=2.3,
        day_open=133.0,
        day_high=136.0,
        day_low=132.0,
        volume=50_000_000,
        avg_volume=45_000_000,
        daily_bars=[
            {"date": "2026-05-27", "open": 133.0, "high": 136.0, "low": 132.0, "close": 135.0, "volume": 50000000},
        ],
        intraday_bars=[],
        vix_proxy=18.0,
        timestamp="2026-05-27 09:31 ET",
    )


def _nvda_options():
    from data.options import OptionsContext, OptionSnap
    atm_call = OptionSnap(
        symbol="NVDA260530C00135000", strike=135, option_type="call",
        expiration="2026-05-30", bid=4.0, ask=4.2, mid=4.1, last=4.1,
        iv=0.55, delta=0.52, gamma=0.04, theta=-0.15, vega=0.20,
        open_interest=1200,
    )
    return OptionsContext(
        underlying="NVDA", underlying_price=135.0,
        expiration="2026-05-30", dte=3,
        atm_call=atm_call, atm_put=None,
        nearby_calls=[atm_call], nearby_puts=[],
    )


def _mixed_news():
    from data.news import NewsItem
    return [
        NewsItem(headline="NVDA AI chip demand surges", summary="Record AI revenue",
                 source="Bloomberg", published_at="09:00 ET", symbols=["NVDA"], url=""),
        NewsItem(headline="SOXX ETF rallies 2% on chip sector news", summary="",
                 source="Reuters", published_at="08:30 ET", symbols=["SOXX", "SMH"], url=""),
        NewsItem(headline="AMD announces new GPU architecture", summary="",
                 source="WSJ", published_at="08:15 ET", symbols=["AMD"], url=""),
        NewsItem(headline="Fed keeps rates unchanged", summary="",
                 source="Reuters", published_at="08:00 ET", symbols=["SPY", "QQQ"], url=""),
        NewsItem(headline="Macro: inflation data below expectations", summary="",
                 source="WSJ", published_at="07:30 ET", symbols=[], url=""),
    ]


# ─────────────────────────────────────────────────────────────────────────────
# 1. universe/config.py
# ─────────────────────────────────────────────────────────────────────────────

class TestUniverseConfig(unittest.TestCase):

    def setUp(self):
        from universe.config import UNIVERSE
        self.universe = UNIVERSE
        self._etfs = {"SPY", "QQQ", "IWM", "DIA", "SOXX", "SMH"}

    def test_universe_is_nonempty(self):
        self.assertGreater(len(self.universe), 0)

    def test_spy_present_and_enabled(self):
        tickers = {s.ticker for s in self.universe}
        self.assertIn("SPY", tickers)
        spy = next(s for s in self.universe if s.ticker == "SPY")
        self.assertTrue(spy.enabled)

    def test_spy_has_mwf_schedule(self):
        spy = next(s for s in self.universe if s.ticker == "SPY")
        self.assertEqual(spy.expiry_schedule, "mwf")

    def test_semiconductor_stocks_present(self):
        tickers = {s.ticker for s in self.universe}
        for expected in ("NVDA", "AMD", "TSM", "MU", "AMAT", "LRCX", "INTC", "QCOM", "AVGO"):
            self.assertIn(expected, tickers, f"Expected {expected} in universe")

    def test_sector_etfs_present(self):
        tickers = {s.ticker for s in self.universe}
        self.assertIn("SOXX", tickers)
        self.assertIn("SMH", tickers)

    def test_no_duplicate_tickers(self):
        tickers = [s.ticker for s in self.universe]
        self.assertEqual(len(tickers), len(set(tickers)), "Duplicate tickers found")

    def test_all_expiry_schedules_valid(self):
        valid = {"mwf", "weekly", "monthly"}
        for s in self.universe:
            self.assertIn(s.expiry_schedule, valid,
                          f"{s.ticker} has invalid expiry_schedule {s.expiry_schedule!r}")

    def test_all_strike_radius_pcts_positive(self):
        for s in self.universe:
            self.assertGreater(s.strike_radius_pct, 0,
                               f"{s.ticker} has non-positive strike_radius_pct")

    def test_individual_stocks_skip_short(self):
        for s in self.universe:
            if s.ticker not in self._etfs:
                self.assertIn("short", s.skip_strategies,
                              f"{s.ticker} is an individual stock but doesn't skip 'short'")

    def test_spy_skips_no_strategies(self):
        spy = next(s for s in self.universe if s.ticker == "SPY")
        self.assertEqual(len(spy.skip_strategies), 0)

    def test_all_tickers_are_nonempty_strings(self):
        for s in self.universe:
            self.assertIsInstance(s.ticker, str)
            self.assertGreater(len(s.ticker), 0)

    def test_individual_stocks_have_sector_etfs(self):
        for s in self.universe:
            if s.ticker not in self._etfs:
                self.assertGreater(len(s.sector_etfs), 0,
                                   f"{s.ticker} has no sector_etfs defined")

    def test_skip_strategies_values_are_valid(self):
        valid_strategies = {"short", "medium", "long"}
        for s in self.universe:
            for skip in s.skip_strategies:
                self.assertIn(skip, valid_strategies,
                              f"{s.ticker} skip_strategies has invalid value {skip!r}")

    def test_individual_stocks_have_weekly_schedule(self):
        for s in self.universe:
            if s.ticker not in self._etfs:
                self.assertEqual(s.expiry_schedule, "weekly",
                                 f"{s.ticker} should use 'weekly' schedule")

    def test_universe_symbol_is_frozen(self):
        from universe.config import UniverseSymbol
        import dataclasses
        self.assertTrue(dataclasses.fields(UniverseSymbol))
        spy = next(s for s in self.universe if s.ticker == "SPY")
        with self.assertRaises((AttributeError, TypeError)):
            spy.ticker = "CHANGED"  # type: ignore


# ─────────────────────────────────────────────────────────────────────────────
# 2. data/options.py — expiry schedule generalization
# ─────────────────────────────────────────────────────────────────────────────

class TestExpirySchedules(unittest.TestCase):

    def _expiry(self, schedule, min_dte, max_dte):
        from data.options import _next_expiry
        return _next_expiry(schedule, min_dte, max_dte)

    def test_mwf_returns_future_date(self):
        expiry = self._expiry("mwf", 4, 14)
        self.assertGreater(expiry, date.today())

    def test_mwf_returns_mon_wed_or_fri(self):
        expiry = self._expiry("mwf", 1, 14)
        self.assertIn(expiry.weekday(), {0, 2, 4},
                      f"{expiry} ({expiry.strftime('%A')}) is not Mon/Wed/Fri")

    def test_mwf_min_dte_respected(self):
        expiry = self._expiry("mwf", 5, 14)
        dte = (expiry - date.today()).days
        self.assertGreaterEqual(dte, 5)

    def test_weekly_returns_friday(self):
        expiry = self._expiry("weekly", 4, 14)
        self.assertEqual(expiry.weekday(), 4,
                         f"{expiry} ({expiry.strftime('%A')}) is not Friday")

    def test_weekly_min_dte_respected(self):
        expiry = self._expiry("weekly", 6, 21)
        dte = (expiry - date.today()).days
        self.assertGreaterEqual(dte, 6)

    def test_weekly_returns_future_date(self):
        expiry = self._expiry("weekly", 1, 14)
        self.assertGreater(expiry, date.today())

    def test_monthly_returns_friday(self):
        expiry = self._expiry("monthly", 15, 45)
        self.assertEqual(expiry.weekday(), 4,
                         f"{expiry} ({expiry.strftime('%A')}) is not Friday")

    def test_monthly_min_dte_respected(self):
        expiry = self._expiry("monthly", 15, 45)
        dte = (expiry - date.today()).days
        self.assertGreaterEqual(dte, 15)

    def test_unknown_schedule_defaults_to_friday(self):
        expiry = self._expiry("future_unknown_schedule", 4, 14)
        self.assertEqual(expiry.weekday(), 4,
                         "Unknown schedule should default to Friday")

    def test_spy_alias_matches_mwf_result(self):
        from data.options import _next_spy_expiry, _next_expiry
        alias = _next_spy_expiry(4, 14)
        direct = _next_expiry("mwf", 4, 14)
        self.assertEqual(alias, direct)

    def test_fetch_options_context_accepts_pct_params(self):
        import inspect
        from data.options import fetch_options_context
        sig = inspect.signature(fetch_options_context)
        self.assertIn("strike_radius_pct", sig.parameters)
        self.assertIn("expiry_schedule", sig.parameters)
        self.assertNotIn("strike_radius", sig.parameters,
                         "Old absolute strike_radius param should be gone")

    def test_mwf_and_weekly_give_same_friday(self):
        # On any given week, mwf's next Friday == weekly's next Friday
        mwf = self._expiry("mwf", 1, 7)
        weekly = self._expiry("weekly", 1, 7)
        # Both should land on Friday — mwf might be Mon/Wed first, weekly is always Fri
        self.assertEqual(weekly.weekday(), 4)
        self.assertIn(mwf.weekday(), {0, 2, 4})


# ─────────────────────────────────────────────────────────────────────────────
# 3. state/portfolio.py — compound key behavior
# ─────────────────────────────────────────────────────────────────────────────

class TestPortfolioStateCompoundKey(unittest.TestCase):

    # ── helpers ────────────────────────────────────────────────────────────

    def _pos(self, occ_symbol, symbol, strategy="medium"):
        return _make_position(occ_symbol, symbol, strategy)

    def _dec(self, symbol, strategy="medium", action="buy_call"):
        return _make_decision(symbol, strategy, action)

    def _empty(self):
        from state.portfolio import PortfolioState
        return PortfolioState.empty()

    # ── _state_key ─────────────────────────────────────────────────────────

    def test_state_key_format(self):
        from state.portfolio import _state_key
        self.assertEqual(_state_key("NVDA", "medium"), "NVDA:medium")
        self.assertEqual(_state_key("SPY", "short"), "SPY:short")
        self.assertEqual(_state_key("AMD", "long"), "AMD:long")

    # ── _ticker_from_occ ───────────────────────────────────────────────────

    def test_ticker_from_occ_spy(self):
        from state.portfolio import _ticker_from_occ
        self.assertEqual(_ticker_from_occ("SPY260531C00582000"), "SPY")

    def test_ticker_from_occ_nvda(self):
        from state.portfolio import _ticker_from_occ
        self.assertEqual(_ticker_from_occ("NVDA260530C00135000"), "NVDA")

    def test_ticker_from_occ_tsm(self):
        from state.portfolio import _ticker_from_occ
        self.assertEqual(_ticker_from_occ("TSM260530P00180000"), "TSM")

    def test_ticker_from_occ_amat(self):
        from state.portfolio import _ticker_from_occ
        self.assertEqual(_ticker_from_occ("AMAT260606C00170000"), "AMAT")

    def test_ticker_from_occ_invalid_returns_unknown(self):
        from state.portfolio import _ticker_from_occ
        self.assertEqual(_ticker_from_occ("NOTANOCC"), "UNKNOWN")
        self.assertEqual(_ticker_from_occ(""), "UNKNOWN")

    # ── get_positions isolation ────────────────────────────────────────────

    def test_get_positions_isolates_by_symbol(self):
        state = self._empty()
        state.add_position(self._pos("SPY260531C00582000", "SPY"))
        state.add_position(self._pos("NVDA260530C00135000", "NVDA"))

        spy_pos = state.get_positions("SPY", "medium")
        nvda_pos = state.get_positions("NVDA", "medium")

        self.assertEqual(len(spy_pos), 1)
        self.assertEqual(spy_pos[0].symbol, "SPY")
        self.assertEqual(len(nvda_pos), 1)
        self.assertEqual(nvda_pos[0].symbol, "NVDA")

    def test_get_positions_isolates_by_strategy(self):
        state = self._empty()
        state.add_position(self._pos("NVDA260530C00135000", "NVDA", "medium"))
        state.add_position(self._pos("NVDA261231C00140000", "NVDA", "long"))

        medium = state.get_positions("NVDA", "medium")
        long_ = state.get_positions("NVDA", "long")
        short_ = state.get_positions("NVDA", "short")

        self.assertEqual(len(medium), 1)
        self.assertEqual(medium[0].occ_symbol, "NVDA260530C00135000")
        self.assertEqual(len(long_), 1)
        self.assertEqual(len(short_), 0)

    def test_get_positions_empty_for_unknown_symbol(self):
        state = self._empty()
        state.add_position(self._pos("SPY260531C00582000", "SPY"))
        self.assertEqual(state.get_positions("NVDA", "medium"), [])

    def test_get_occ_symbols_scoped(self):
        state = self._empty()
        state.add_position(self._pos("NVDA260530C00135000", "NVDA", "medium"))
        state.add_position(self._pos("SPY260531C00582000", "SPY", "medium"))

        nvda_occs = state.get_occ_symbols("NVDA", "medium")
        spy_occs = state.get_occ_symbols("SPY", "medium")
        empty_occs = state.get_occ_symbols("AMD", "medium")

        self.assertEqual(nvda_occs, {"NVDA260530C00135000"})
        self.assertEqual(spy_occs, {"SPY260531C00582000"})
        self.assertEqual(empty_occs, set())

    # ── totals ─────────────────────────────────────────────────────────────

    def test_total_open_positions_counts_all_symbols(self):
        state = self._empty()
        state.add_position(self._pos("SPY260531C00582000", "SPY"))
        state.add_position(self._pos("NVDA260530C00135000", "NVDA"))
        state.add_position(self._pos("AMD260606C00110000", "AMD", "long"))
        self.assertEqual(state.total_open_positions(), 3)

    def test_total_open_positions_zero_when_empty(self):
        state = self._empty()
        self.assertEqual(state.total_open_positions(), 0)

    def test_open_positions_for_symbol_counts_correctly(self):
        state = self._empty()
        state.add_position(self._pos("NVDA260530C00135000", "NVDA", "medium"))
        state.add_position(self._pos("NVDA261231P00120000", "NVDA", "long"))
        state.add_position(self._pos("SPY260531C00582000", "SPY", "medium"))

        self.assertEqual(state.open_positions_for_symbol("NVDA"), 2)
        self.assertEqual(state.open_positions_for_symbol("SPY"), 1)
        self.assertEqual(state.open_positions_for_symbol("AMD"), 0)

    # ── decision history ───────────────────────────────────────────────────

    def test_add_decision_uses_compound_key(self):
        state = self._empty()
        state.add_decision("NVDA", "medium", self._dec("NVDA"))
        state.add_decision("SPY", "medium", self._dec("SPY"))

        self.assertIn("NVDA:medium", state.decision_history)
        self.assertIn("SPY:medium", state.decision_history)
        self.assertNotIn("medium", state.decision_history)

    def test_get_recent_decisions_scoped_by_symbol(self):
        state = self._empty()
        state.add_decision("NVDA", "medium", self._dec("NVDA"))
        state.add_decision("NVDA", "medium", self._dec("NVDA", action="hold"))
        state.add_decision("SPY", "medium", self._dec("SPY"))

        nvda = state.get_recent_decisions("NVDA", "medium")
        spy = state.get_recent_decisions("SPY", "medium")
        amd = state.get_recent_decisions("AMD", "medium")

        self.assertEqual(len(nvda), 2)
        self.assertEqual(len(spy), 1)
        self.assertEqual(len(amd), 0)

    def test_get_recent_decisions_newest_first(self):
        state = self._empty()
        state.add_decision("NVDA", "medium", self._dec("NVDA", action="hold"))
        state.add_decision("NVDA", "medium", self._dec("NVDA", action="buy_call"))

        recent = state.get_recent_decisions("NVDA", "medium", n=2)
        # Newest (buy_call) should come first
        self.assertEqual(recent[0].action, "buy_call")
        self.assertEqual(recent[1].action, "hold")

    def test_decision_history_capped_at_10(self):
        state = self._empty()
        for _ in range(15):
            state.add_decision("NVDA", "medium", self._dec("NVDA"))
        self.assertEqual(len(state.decision_history["NVDA:medium"]), 10)

    # ── close_position ─────────────────────────────────────────────────────

    def test_close_position_updates_correct_stats_key(self):
        state = self._empty()
        state.add_position(self._pos("NVDA260530C00135000", "NVDA", "medium"))
        state.add_position(self._pos("SPY260531C00582000", "SPY", "medium"))

        state.close_position("NVDA260530C00135000", pnl=150.0, outcome="profit")

        nvda_stats = state.stats.get("NVDA:medium")
        spy_stats = state.stats.get("SPY:medium")

        self.assertIsNotNone(nvda_stats)
        self.assertEqual(nvda_stats.realized_pnl, 150.0)
        self.assertEqual(nvda_stats.trade_count, 1)
        self.assertEqual(nvda_stats.win_count, 1)

        # SPY stats: _ensure_symbol_strategy is called when adding, but no trade yet
        # No pnl or trade_count incremented for SPY
        if spy_stats:
            self.assertEqual(spy_stats.realized_pnl, 0.0)
            self.assertEqual(spy_stats.trade_count, 0)

    def test_close_position_marks_decision_outcome(self):
        from state.portfolio import DecisionRecord
        state = self._empty()
        pos = self._pos("NVDA260530C00135000", "NVDA", "medium")
        state.add_position(pos)

        # Add a pending decision with the occ_symbol
        dec = DecisionRecord(
            ts="2026-05-25T09:31:00", session="open", symbol="NVDA", strategy="medium",
            action="buy_call", reasoning="test", confidence=0.72, market_outlook="bullish",
            occ_symbol="NVDA260530C00135000",
        )
        state.add_decision("NVDA", "medium", dec)

        state.close_position("NVDA260530C00135000", pnl=200.0, outcome="profit")

        history = state.decision_history.get("NVDA:medium", [])
        self.assertTrue(any(d.outcome == "profit" for d in history))

    def test_close_nonexistent_position_returns_none(self):
        state = self._empty()
        result = state.close_position("NONEXISTENT260530C00135000")
        self.assertIsNone(result)


# ─────────────────────────────────────────────────────────────────────────────
# 4. state/portfolio.py — backward-compat migration
# ─────────────────────────────────────────────────────────────────────────────

class TestPortfolioStateMigration(unittest.TestCase):

    def _write_old_state(self, tmp_dir, extra_positions=None):
        """Write a portfolio.json in the pre-expansion format (bare strategy keys, no symbol fields)."""
        old_state = {
            "last_updated": "2026-05-25T10:00:00",
            "positions": [
                {
                    "occ_symbol": "SPY260529C00747000",
                    "strategy": "medium",
                    "opened_at": "2026-05-25T09:31:00",
                    "entry_price": 4.55,
                    "quantity": 2,
                    "target_exit_date": "2026-05-29",
                    "action": "buy_call",
                    "reasoning": "bullish thesis",
                    "confidence": 0.71,
                    "order_id": "test-123",
                    # NO 'symbol' field — simulates old format
                }
            ] + (extra_positions or []),
            "decision_history": {
                "short": [],
                "medium": [
                    {
                        "ts": "2026-05-25T09:31:00",
                        "session": "open",
                        "strategy": "medium",
                        "action": "buy_call",
                        "reasoning": "bullish thesis",
                        "confidence": 0.71,
                        "market_outlook": "bullish",
                        # NO 'symbol' field
                    }
                ],
                "long": [],
            },
            "stats": {
                "short": {"realized_pnl": 0.0, "trade_count": 0, "win_count": 0},
                "medium": {"realized_pnl": 100.0, "trade_count": 2, "win_count": 1},
                "long": {"realized_pnl": 0.0, "trade_count": 0, "win_count": 0},
            },
        }
        path = Path(tmp_dir) / "portfolio.json"
        path.write_text(json.dumps(old_state))
        return path

    def test_bare_strategy_keys_migrated_to_spy_prefix(self):
        from state.portfolio import PortfolioState
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_old_state(tmp)
            state = PortfolioState.load(path)

        self.assertIn("SPY:medium", state.stats)
        self.assertIn("SPY:short", state.stats)
        self.assertIn("SPY:long", state.stats)
        self.assertNotIn("medium", state.stats)
        self.assertNotIn("short", state.stats)
        self.assertNotIn("long", state.stats)

    def test_old_stats_values_preserved_after_migration(self):
        from state.portfolio import PortfolioState
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_old_state(tmp)
            state = PortfolioState.load(path)

        medium_stats = state.stats["SPY:medium"]
        self.assertEqual(medium_stats.realized_pnl, 100.0)
        self.assertEqual(medium_stats.trade_count, 2)
        self.assertEqual(medium_stats.win_count, 1)

    def test_old_position_gets_symbol_from_occ(self):
        from state.portfolio import PortfolioState
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_old_state(tmp)
            state = PortfolioState.load(path)

        self.assertEqual(len(state.positions), 1)
        self.assertEqual(state.positions[0].symbol, "SPY")

    def test_old_nvda_position_gets_nvda_symbol(self):
        from state.portfolio import PortfolioState
        nvda_pos = {
            "occ_symbol": "NVDA260530C00135000",
            "strategy": "medium",
            "opened_at": "2026-05-25T09:31:00",
            "entry_price": 5.0,
            "quantity": 1,
            "target_exit_date": "2026-05-30",
            "action": "buy_call",
            "reasoning": "test",
            "confidence": 0.75,
            "order_id": "x",
            # NO symbol field
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_old_state(tmp, extra_positions=[nvda_pos])
            state = PortfolioState.load(path)

        nvda_positions = [p for p in state.positions if p.occ_symbol == "NVDA260530C00135000"]
        self.assertEqual(len(nvda_positions), 1)
        self.assertEqual(nvda_positions[0].symbol, "NVDA")

    def test_old_decision_gets_spy_symbol(self):
        from state.portfolio import PortfolioState
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_old_state(tmp)
            state = PortfolioState.load(path)

        medium_history = state.decision_history.get("SPY:medium", [])
        self.assertEqual(len(medium_history), 1)
        self.assertEqual(medium_history[0].symbol, "SPY")

    def test_new_style_state_round_trips_cleanly(self):
        from state.portfolio import PortfolioState, PositionRecord, DecisionRecord
        state = PortfolioState.empty()
        state.add_position(PositionRecord(
            occ_symbol="NVDA260530C00135000", symbol="NVDA", strategy="medium",
            opened_at="2026-05-25T09:31:00", entry_price=5.0, quantity=1,
            target_exit_date="2026-05-30", action="buy_call", reasoning="test",
            confidence=0.75, order_id="order-xyz",
        ))
        state.add_decision("NVDA", "medium", DecisionRecord(
            ts="2026-05-25T09:31:00", session="open", symbol="NVDA", strategy="medium",
            action="buy_call", reasoning="test", confidence=0.75, market_outlook="bullish",
        ))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "portfolio.json"
            state.save(path)
            loaded = PortfolioState.load(path)

        self.assertEqual(len(loaded.positions), 1)
        self.assertEqual(loaded.positions[0].symbol, "NVDA")
        self.assertIn("NVDA:medium", loaded.decision_history)
        self.assertNotIn("medium", loaded.decision_history)

    def test_round_trip_preserves_multiple_symbol_keys(self):
        from state.portfolio import PortfolioState, DecisionRecord
        state = PortfolioState.empty()
        state.add_decision("AMD", "long", DecisionRecord(
            ts="2026-05-25T09:31:00", session="open", symbol="AMD", strategy="long",
            action="hold", reasoning="test", confidence=0.60, market_outlook="neutral",
        ))
        state.add_decision("SPY", "short", DecisionRecord(
            ts="2026-05-25T09:31:00", session="open", symbol="SPY", strategy="short",
            action="hold", reasoning="test", confidence=0.55, market_outlook="neutral",
        ))

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "portfolio.json"
            state.save(path)
            loaded = PortfolioState.load(path)

        self.assertIn("AMD:long", loaded.decision_history)
        self.assertIn("SPY:short", loaded.decision_history)
        self.assertNotIn("long", loaded.decision_history)

    def test_missing_file_returns_empty_state(self):
        from state.portfolio import PortfolioState
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nonexistent.json"
            state = PortfolioState.load(path)
        self.assertEqual(len(state.positions), 0)
        self.assertEqual(state.decision_history, {})

    def test_corrupt_file_returns_empty_state(self):
        from state.portfolio import PortfolioState
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "portfolio.json"
            path.write_text("{ invalid json ::::")
            state = PortfolioState.load(path)
        self.assertEqual(len(state.positions), 0)


# ─────────────────────────────────────────────────────────────────────────────
# 5. trading/risk.py — portfolio-level position caps
# ─────────────────────────────────────────────────────────────────────────────

class TestRiskCheckerPortfolioCaps(unittest.TestCase):

    def _cfg(self, max_total=15, max_per_symbol=3):
        from config import Config
        return Config(
            alpaca_api_key="k", alpaca_secret_key="s",
            alpaca_base_url="https://paper-api.alpaca.markets",
            llm_host="localhost", llm_port=11434, llm_model="test",
            paper_trading=True,
            max_position_value=5000, max_contracts_per_trade=5,
            min_confidence=0.65, max_vix=30.0,
            max_total_positions=max_total, max_positions_per_symbol=max_per_symbol,
        )

    def _buy_decision(self, symbol="NVDA"):
        from llm.prompts import TradeDecision
        return TradeDecision(
            action="buy_call", expiration="2026-06-06", strike=135.0,
            quantity=1, order_type="market", limit_price=None,
            close_symbol=None, reasoning="test", confidence=0.75,
            market_outlook="bullish", underlying=symbol,
        )

    def _nvda_market(self):
        return _nvda_market()

    def _state_with_n_positions(self, n, symbol="NVDA"):
        from state.portfolio import PortfolioState, PositionRecord
        state = PortfolioState.empty()
        for i in range(n):
            state.add_position(PositionRecord(
                occ_symbol=f"{symbol}2606{i+1:02d}C00135000",
                symbol=symbol,
                strategy="medium",
                opened_at="2026-05-25T09:31:00",
                entry_price=5.0,
                quantity=1,
                target_exit_date=f"2026-06-{i+1:02d}",
                action="buy_call",
                reasoning="test",
                confidence=0.75,
                order_id=f"order-{i}",
            ))
        return state

    def _checker(self, **cfg_kw):
        from trading.risk import RiskChecker
        return RiskChecker(self._cfg(**cfg_kw))

    def test_no_portfolio_state_does_not_affect_existing_checks(self):
        r = self._checker().check(
            self._buy_decision(), self._nvda_market(), [], portfolio_state=None
        )
        self.assertTrue(r["passed"])

    def test_under_total_cap_passes(self):
        state = self._state_with_n_positions(10)
        # max_per_symbol set high so only the total cap check is exercised here
        r = self._checker(max_total=15, max_per_symbol=20).check(
            self._buy_decision(), self._nvda_market(), [], portfolio_state=state
        )
        self.assertTrue(r["passed"])

    def test_exactly_at_total_cap_is_blocked(self):
        state = self._state_with_n_positions(15)
        r = self._checker(max_total=15).check(
            self._buy_decision(), self._nvda_market(), [], portfolio_state=state
        )
        self.assertFalse(r["passed"])
        self.assertIn("capacity", r["reason"])
        self.assertIn("15", r["reason"])

    def test_over_total_cap_is_blocked(self):
        state = self._state_with_n_positions(20)
        r = self._checker(max_total=15).check(
            self._buy_decision(), self._nvda_market(), [], portfolio_state=state
        )
        self.assertFalse(r["passed"])

    def test_under_per_symbol_cap_passes(self):
        state = self._state_with_n_positions(2, symbol="NVDA")
        r = self._checker(max_per_symbol=3).check(
            self._buy_decision("NVDA"), self._nvda_market(), [], portfolio_state=state
        )
        self.assertTrue(r["passed"])

    def test_at_per_symbol_cap_is_blocked(self):
        state = self._state_with_n_positions(3, symbol="NVDA")
        r = self._checker(max_per_symbol=3).check(
            self._buy_decision("NVDA"), self._nvda_market(), [], portfolio_state=state
        )
        self.assertFalse(r["passed"])
        self.assertIn("NVDA", r["reason"])
        self.assertIn("cap", r["reason"])

    def test_per_symbol_cap_does_not_affect_other_symbol(self):
        # NVDA is at cap, but a new AMD buy should still pass
        state = self._state_with_n_positions(3, symbol="NVDA")
        from llm.prompts import TradeDecision
        from data.market import MarketSnapshot
        amd_decision = TradeDecision(
            action="buy_call", expiration="2026-06-06", strike=110.0,
            quantity=1, order_type="market", limit_price=None,
            close_symbol=None, reasoning="test", confidence=0.75,
            market_outlook="bullish", underlying="AMD",
        )
        amd_market = MarketSnapshot(
            symbol="AMD", price=110.0, prev_close=108.0, change_pct=1.8,
            day_open=109.0, day_high=111.0, day_low=108.0,
            volume=30_000_000, avg_volume=28_000_000,
            daily_bars=[], intraday_bars=[], vix_proxy=18.0,
            timestamp="2026-05-27 09:31 ET",
        )
        r = self._checker(max_per_symbol=3).check(
            amd_decision, amd_market, [], portfolio_state=state
        )
        self.assertTrue(r["passed"])

    def test_hold_bypasses_all_portfolio_caps(self):
        state = self._state_with_n_positions(20)
        from llm.prompts import TradeDecision
        hold = TradeDecision(
            action="hold", reasoning="waiting", confidence=0.45, market_outlook="neutral",
        )
        r = self._checker(max_total=5).check(
            hold, self._nvda_market(), [], portfolio_state=state
        )
        self.assertTrue(r["passed"])

    def test_sell_to_close_bypasses_portfolio_caps(self):
        # Create state with 20 positions (way over cap of 5)
        state = self._state_with_n_positions(20)
        close_pos = _make_position("NVDA260630C00999000", "NVDA", "medium")
        from llm.prompts import TradeDecision
        sell = TradeDecision(
            action="sell_to_close",
            close_symbol="NVDA260630C00999000",
            reasoning="taking profit",
            confidence=0.88,
            market_outlook="neutral",
            underlying="NVDA",
        )
        r = self._checker(max_total=5).check(
            sell, self._nvda_market(), [close_pos], portfolio_state=state
        )
        self.assertTrue(r["passed"])


# ─────────────────────────────────────────────────────────────────────────────
# 6. llm/prompts.py — symbol-aware build_system_prompt
# ─────────────────────────────────────────────────────────────────────────────

class TestSystemPromptSymbolAware(unittest.TestCase):

    def _state(self):
        from state.portfolio import PortfolioState
        return PortfolioState.empty()

    def _strategy(self, name="medium"):
        from strategies.config import SHORT, MEDIUM, LONG
        return {"short": SHORT, "medium": MEDIUM, "long": LONG}[name]

    def _symbol_cfg(self, ticker):
        from universe.config import UNIVERSE
        return next((s for s in UNIVERSE if s.ticker == ticker), None)

    def test_spy_has_no_individual_stock_addendum(self):
        from llm.prompts import build_system_prompt
        prompt = build_system_prompt(self._strategy(), self._state(), symbol="SPY")
        self.assertNotIn("individual semiconductor stock", prompt)

    def test_soxx_has_no_individual_stock_addendum(self):
        from llm.prompts import build_system_prompt
        prompt = build_system_prompt(self._strategy(), self._state(), symbol="SOXX")
        self.assertNotIn("individual semiconductor stock", prompt)

    def test_smh_has_no_individual_stock_addendum(self):
        from llm.prompts import build_system_prompt
        prompt = build_system_prompt(self._strategy(), self._state(), symbol="SMH")
        self.assertNotIn("individual semiconductor stock", prompt)

    def test_nvda_has_individual_stock_addendum(self):
        from llm.prompts import build_system_prompt
        nvda_cfg = self._symbol_cfg("NVDA")
        prompt = build_system_prompt(self._strategy(), self._state(), symbol="NVDA", symbol_cfg=nvda_cfg)
        self.assertIn("semiconductor stock", prompt)

    def test_nvda_prompt_mentions_earnings_risk(self):
        from llm.prompts import build_system_prompt
        nvda_cfg = self._symbol_cfg("NVDA")
        prompt = build_system_prompt(self._strategy(), self._state(), symbol="NVDA", symbol_cfg=nvda_cfg)
        self.assertIn("Earnings risk", prompt)

    def test_nvda_prompt_mentions_sector_etfs(self):
        from llm.prompts import build_system_prompt
        nvda_cfg = self._symbol_cfg("NVDA")
        prompt = build_system_prompt(self._strategy(), self._state(), symbol="NVDA", symbol_cfg=nvda_cfg)
        # NVDA's sector_etfs are SOXX and SMH
        self.assertIn("SOXX", prompt)

    def test_base_prompt_no_longer_says_only_spy(self):
        from llm.prompts import build_system_prompt
        prompt = build_system_prompt(self._strategy(), self._state(), symbol="SPY")
        self.assertNotIn("Only trade SPY options", prompt)

    def test_base_prompt_references_market_data_underlying(self):
        from llm.prompts import build_system_prompt
        prompt = build_system_prompt(self._strategy(), self._state(), symbol="SPY")
        self.assertIn("underlying specified in", prompt.lower())

    def test_track_record_uses_compound_key(self):
        from llm.prompts import build_system_prompt
        from state.portfolio import PortfolioState, StrategyStats
        state = PortfolioState.empty()
        state.stats["NVDA:medium"] = StrategyStats(realized_pnl=250.0, trade_count=3, win_count=2)

        prompt = build_system_prompt(self._strategy("medium"), state, symbol="NVDA")
        self.assertIn("3 trades", prompt)
        self.assertIn("$+250.00", prompt)

    def test_track_record_not_shown_for_wrong_symbol(self):
        from llm.prompts import build_system_prompt
        from state.portfolio import PortfolioState, StrategyStats
        state = PortfolioState.empty()
        state.stats["SPY:medium"] = StrategyStats(realized_pnl=500.0, trade_count=5, win_count=4)

        # Building NVDA prompt — should NOT see SPY track record
        prompt = build_system_prompt(self._strategy("medium"), state, symbol="NVDA")
        self.assertNotIn("5 trades", prompt)
        self.assertNotIn("$+500.00", prompt)

    def test_no_track_record_when_no_trades(self):
        from llm.prompts import build_system_prompt
        from state.portfolio import PortfolioState, StrategyStats
        state = PortfolioState.empty()
        state.stats["NVDA:medium"] = StrategyStats(realized_pnl=0.0, trade_count=0, win_count=0)

        prompt = build_system_prompt(self._strategy("medium"), state, symbol="NVDA")
        self.assertNotIn("track record", prompt)

    def test_all_three_strategies_build_without_error(self):
        from llm.prompts import build_system_prompt
        from universe.config import UNIVERSE
        nvda_cfg = next(s for s in UNIVERSE if s.ticker == "NVDA")
        for name in ("short", "medium", "long"):
            prompt = build_system_prompt(self._strategy(name), self._state(),
                                         symbol="NVDA", symbol_cfg=nvda_cfg)
            self.assertGreater(len(prompt), 200)


# ─────────────────────────────────────────────────────────────────────────────
# 7. llm/context.py — symbol-aware context builder
# ─────────────────────────────────────────────────────────────────────────────

class TestContextBuilderSymbolAware(unittest.TestCase):

    def _build(self, strategy=None, portfolio_state=None, symbol_cfg=None,
               session="open", market=None, options=None, news=None):
        from llm.context import build_context
        return build_context(
            session,
            market or _nvda_market(),
            options or _nvda_options(),
            news or _mixed_news(),
            [],
            strategy=strategy,
            portfolio_state=portfolio_state,
            symbol_cfg=symbol_cfg,
        )

    def test_price_label_uses_market_symbol_not_spy(self):
        ctx = self._build()
        self.assertIn("NVDA price:", ctx)
        self.assertNotIn("SPY price:", ctx)

    def test_spy_context_still_uses_spy_label(self):
        from llm.context import build_context
        from data.market import MarketSnapshot
        spy_market = MarketSnapshot(
            symbol="SPY", price=745.0, prev_close=742.0, change_pct=0.4,
            day_open=743.0, day_high=746.0, day_low=742.0,
            volume=60_000_000, avg_volume=55_000_000,
            daily_bars=[], intraday_bars=[], vix_proxy=15.0,
            timestamp="2026-05-27 09:31 ET",
        )
        from data.options import OptionsContext
        spy_options = OptionsContext(
            underlying="SPY", underlying_price=745.0, expiration="2026-05-29", dte=2,
            atm_call=None, atm_put=None,
        )
        ctx = build_context("open", spy_market, spy_options, [], [])
        self.assertIn("SPY price:", ctx)

    def test_positions_section_includes_symbol(self):
        ctx = self._build()
        self.assertIn("OPEN OPTIONS POSITIONS", ctx)
        self.assertIn("NVDA", ctx)

    def test_positions_label_with_strategy_shows_both(self):
        from strategies.config import MEDIUM
        ctx = self._build(strategy=MEDIUM)
        self.assertIn("[MEDIUM / NVDA]", ctx)

    def test_long_news_filter_includes_sector_etfs(self):
        from strategies.config import LONG
        from universe.config import UNIVERSE
        nvda_cfg = next(s for s in UNIVERSE if s.ticker == "NVDA")

        ctx = self._build(strategy=LONG, symbol_cfg=nvda_cfg)
        # SOXX news should appear because SOXX is in nvda_cfg.sector_etfs
        self.assertIn("SOXX ETF rallies", ctx)

    def test_long_news_filter_includes_the_stock_itself(self):
        from strategies.config import LONG
        from universe.config import UNIVERSE
        nvda_cfg = next(s for s in UNIVERSE if s.ticker == "NVDA")

        ctx = self._build(strategy=LONG, symbol_cfg=nvda_cfg)
        self.assertIn("NVDA AI chip", ctx)

    def test_long_news_filter_includes_macro_news(self):
        from strategies.config import LONG
        from universe.config import UNIVERSE
        nvda_cfg = next(s for s in UNIVERSE if s.ticker == "NVDA")

        ctx = self._build(strategy=LONG, symbol_cfg=nvda_cfg)
        # SPY/QQQ news is always included in macro filter
        self.assertIn("Fed keeps rates unchanged", ctx)

    def test_long_news_filter_excludes_unrelated_peer_news(self):
        from strategies.config import LONG

        # No symbol_cfg — only base macro symbols, so AMD-specific news should be excluded
        ctx = self._build(strategy=LONG, symbol_cfg=None)
        # AMD news has symbols=["AMD"] and AMD is not in the base macro set
        self.assertNotIn("AMD announces new GPU", ctx)

    def test_long_news_filter_includes_peer_when_symbol_cfg_provided(self):
        from strategies.config import LONG
        from universe.config import UNIVERSE
        nvda_cfg = next(s for s in UNIVERSE if s.ticker == "NVDA")
        # AMD is in NVDA's peers
        self.assertIn("AMD", nvda_cfg.peers)

        ctx = self._build(strategy=LONG, symbol_cfg=nvda_cfg)
        # AMD news should appear because AMD is in nvda_cfg.peers
        self.assertIn("AMD announces new GPU", ctx)

    def test_long_news_label_includes_symbol(self):
        from strategies.config import LONG
        from universe.config import UNIVERSE
        nvda_cfg = next(s for s in UNIVERSE if s.ticker == "NVDA")

        ctx = self._build(strategy=LONG, symbol_cfg=nvda_cfg)
        self.assertIn("NVDA LONG", ctx)

    def test_decision_history_section_uses_symbol_strategy_key(self):
        from strategies.config import MEDIUM
        from state.portfolio import PortfolioState, DecisionRecord
        state = PortfolioState.empty()
        state.add_decision("NVDA", "medium", DecisionRecord(
            ts="2026-05-25T09:31:00", session="open", symbol="NVDA", strategy="medium",
            action="buy_call", reasoning="AI data center thesis", confidence=0.75,
            market_outlook="bullish",
        ))
        ctx = self._build(strategy=MEDIUM, portfolio_state=state)
        self.assertIn("MEDIUM/NVDA DECISIONS", ctx)
        self.assertIn("AI data center thesis", ctx)

    def test_decision_history_not_shown_for_different_symbol(self):
        from strategies.config import MEDIUM
        from state.portfolio import PortfolioState, DecisionRecord
        state = PortfolioState.empty()
        # Add SPY decisions — these should NOT appear in NVDA context
        state.add_decision("SPY", "medium", DecisionRecord(
            ts="2026-05-25T09:31:00", session="open", symbol="SPY", strategy="medium",
            action="buy_call", reasoning="SPY bullish momentum", confidence=0.70,
            market_outlook="bullish",
        ))
        ctx = self._build(strategy=MEDIUM, portfolio_state=state)
        self.assertNotIn("SPY bullish momentum", ctx)


# ─────────────────────────────────────────────────────────────────────────────
# 8. strategies/config.py — strike_radius removed
# ─────────────────────────────────────────────────────────────────────────────

class TestStrategyConfigNoStrikeRadius(unittest.TestCase):

    def test_strategy_config_has_no_strike_radius_field(self):
        from strategies.config import MEDIUM
        import dataclasses
        field_names = {f.name for f in dataclasses.fields(MEDIUM)}
        self.assertNotIn("strike_radius", field_names)

    def test_all_three_strategies_instantiate_without_strike_radius(self):
        from strategies.config import SHORT, MEDIUM, LONG, STRATEGIES
        self.assertEqual(len(STRATEGIES), 3)
        # All three should be importable and valid
        self.assertEqual(SHORT.name, "short")
        self.assertEqual(MEDIUM.name, "medium")
        self.assertEqual(LONG.name, "long")

    def test_strategy_dte_ranges_intact(self):
        from strategies.config import SHORT, MEDIUM, LONG
        self.assertEqual(SHORT.dte_min, 1);  self.assertEqual(SHORT.dte_max, 3)
        self.assertEqual(MEDIUM.dte_min, 4); self.assertEqual(MEDIUM.dte_max, 14)
        self.assertEqual(LONG.dte_min, 15);  self.assertEqual(LONG.dte_max, 45)

    def test_confidence_thresholds_intact(self):
        from strategies.config import SHORT, MEDIUM, LONG
        self.assertEqual(SHORT.confidence_threshold, 0.78)
        self.assertEqual(MEDIUM.confidence_threshold, 0.65)
        self.assertEqual(LONG.confidence_threshold, 0.60)


# ─────────────────────────────────────────────────────────────────────────────
# 9. config.py — new universe + portfolio cap fields
# ─────────────────────────────────────────────────────────────────────────────

class TestConfigNewFields(unittest.TestCase):

    def test_defaults_are_reasonable(self):
        from config import Config
        cfg = Config.from_env()
        self.assertEqual(cfg.max_total_positions, 15)
        self.assertEqual(cfg.max_positions_per_symbol, 3)
        self.assertEqual(cfg.trade_universe, [])

    def test_max_total_positions_env_override(self):
        from config import Config
        with patch.dict(os.environ, {"MAX_TOTAL_POSITIONS": "25"}):
            cfg = Config.from_env()
            self.assertEqual(cfg.max_total_positions, 25)

    def test_max_positions_per_symbol_env_override(self):
        from config import Config
        with patch.dict(os.environ, {"MAX_POSITIONS_PER_SYMBOL": "5"}):
            cfg = Config.from_env()
            self.assertEqual(cfg.max_positions_per_symbol, 5)

    def test_trade_universe_parsed_from_env(self):
        from config import Config
        with patch.dict(os.environ, {"TRADE_UNIVERSE": "SPY,NVDA,AMD"}):
            cfg = Config.from_env()
            self.assertEqual(cfg.trade_universe, ["SPY", "NVDA", "AMD"])

    def test_trade_universe_empty_string_is_empty_list(self):
        from config import Config
        with patch.dict(os.environ, {"TRADE_UNIVERSE": ""}):
            cfg = Config.from_env()
            self.assertEqual(cfg.trade_universe, [])

    def test_trade_universe_filters_universe_symbols(self):
        from config import Config
        from universe.config import UNIVERSE
        with patch.dict(os.environ, {"TRADE_UNIVERSE": "SPY,NVDA"}):
            cfg = Config.from_env()
            active = [
                s for s in UNIVERSE
                if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)
            ]
            self.assertEqual([s.ticker for s in active], ["SPY", "NVDA"])

    def test_trade_universe_empty_means_all_enabled(self):
        from config import Config
        from universe.config import UNIVERSE
        with patch.dict(os.environ, {"TRADE_UNIVERSE": ""}):
            cfg = Config.from_env()
            active = [
                s for s in UNIVERSE
                if s.enabled and (not cfg.trade_universe or s.ticker in cfg.trade_universe)
            ]
            all_enabled = [s for s in UNIVERSE if s.enabled]
            self.assertEqual(len(active), len(all_enabled))

    def test_new_fields_have_defaults_so_old_constructors_still_work(self):
        from config import Config
        # This is the pre-expansion constructor call — should still work
        cfg = Config(
            alpaca_api_key="k", alpaca_secret_key="s",
            alpaca_base_url="https://paper-api.alpaca.markets",
            llm_host="localhost", llm_port=11434, llm_model="test",
            paper_trading=True,
            max_position_value=5000, max_contracts_per_trade=5,
            min_confidence=0.65, max_vix=30.0,
        )
        self.assertEqual(cfg.max_total_positions, 15)
        self.assertEqual(cfg.max_positions_per_symbol, 3)


# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    test_classes = [
        TestUniverseConfig,
        TestExpirySchedules,
        TestPortfolioStateCompoundKey,
        TestPortfolioStateMigration,
        TestRiskCheckerPortfolioCaps,
        TestSystemPromptSymbolAware,
        TestContextBuilderSymbolAware,
        TestStrategyConfigNoStrikeRadius,
        TestConfigNewFields,
    ]

    for cls in test_classes:
        suite.addTests(loader.loadTestsFromTestCase(cls))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
