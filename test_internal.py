"""
Tests for all internal components that don't require live APIs.
Run: .venv/bin/python test_internal.py
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# ── make project root importable ─────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

# ── stub out ALPACA_API_KEY / ALPACA_SECRET_KEY so config doesn't blow up ────
os.environ.setdefault("ALPACA_API_KEY", "test_key")
os.environ.setdefault("ALPACA_SECRET_KEY", "test_secret")


# ─────────────────────────────────────────────────────────────────────────────
# helpers
# ─────────────────────────────────────────────────────────────────────────────

def _mock_position(symbol: str, qty: int = 2, unrealized_pl: float = 45.0, pct: float = 0.12):
    p = MagicMock()
    p.symbol = symbol
    p.qty = str(qty)
    p.avg_entry_price = "3.20"
    p.unrealized_pl = str(unrealized_pl)
    p.unrealized_plpc = str(pct)
    from alpaca.trading.enums import AssetClass
    p.asset_class = AssetClass.US_OPTION
    return p


def _mock_market():
    from data.market import MarketSnapshot
    return MarketSnapshot(
        symbol="SPY",
        price=582.50,
        prev_close=580.10,
        change_pct=0.41,
        day_open=580.75,
        day_high=583.20,
        day_low=579.50,
        volume=45_000_000,
        avg_volume=52_000_000,
        daily_bars=[
            {"date": "2026-05-20", "open": 575.0, "high": 577.0, "low": 574.0, "close": 576.5, "volume": 48000000},
            {"date": "2026-05-21", "open": 576.5, "high": 579.0, "low": 575.0, "close": 578.0, "volume": 51000000},
            {"date": "2026-05-22", "open": 578.0, "high": 581.0, "low": 577.5, "close": 580.1, "volume": 49000000},
            {"date": "2026-05-23", "open": 580.1, "high": 582.0, "low": 579.0, "close": 581.5, "volume": 47000000},
            {"date": "2026-05-24", "open": 580.75, "high": 583.20, "low": 579.50, "close": 582.5, "volume": 45000000},
        ],
        intraday_bars=[
            {"time": "09:31", "open": 580.75, "high": 581.20, "low": 580.50, "close": 581.0, "volume": 500000},
            {"time": "09:36", "open": 581.0, "high": 582.0, "low": 580.8, "close": 581.8, "volume": 480000},
            {"time": "09:41", "open": 581.8, "high": 583.2, "low": 581.5, "close": 582.5, "volume": 550000},
        ],
        vix_proxy=14.8,
        timestamp="2026-05-24 09:41 ET",
    )


def _mock_options():
    from data.options import OptionsContext, OptionSnap

    def _snap(symbol, strike, opt_type, bid, ask, iv, delta):
        return OptionSnap(
            symbol=symbol, strike=strike, option_type=opt_type,
            expiration="2026-05-31", bid=bid, ask=ask,
            mid=round((bid + ask) / 2, 2), last=round((bid + ask) / 2, 2),
            iv=iv, delta=delta, gamma=0.05, theta=-0.12, vega=0.18,
            open_interest=5200,
        )

    atm_call = _snap("SPY260531C00582000", 582, "call", 3.10, 3.30, 0.148, 0.51)
    atm_put  = _snap("SPY260531P00582000", 582, "put",  2.90, 3.10, 0.151, -0.49)

    return OptionsContext(
        underlying="SPY",
        underlying_price=582.50,
        expiration="2026-05-31",
        dte=7,
        atm_call=atm_call,
        atm_put=atm_put,
        nearby_calls=[
            _snap("SPY260531C00580000", 580, "call", 4.10, 4.30, 0.151, 0.58),
            atm_call,
            _snap("SPY260531C00584000", 584, "call", 2.20, 2.40, 0.144, 0.44),
            _snap("SPY260531C00586000", 586, "call", 1.40, 1.60, 0.140, 0.37),
        ],
        nearby_puts=[
            _snap("SPY260531P00578000", 578, "put", 1.50, 1.70, 0.140, -0.38),
            _snap("SPY260531P00580000", 580, "put", 2.10, 2.30, 0.145, -0.44),
            atm_put,
            _snap("SPY260531P00584000", 584, "put", 3.90, 4.10, 0.154, -0.56),
        ],
    )


def _mock_news():
    from data.news import NewsItem
    return [
        NewsItem(
            headline="Fed holds rates steady, signals patience on cuts",
            summary="Federal Reserve maintains its target range; chair says data is mixed.",
            source="Reuters",
            published_at="08:30 ET",
            symbols=["SPY", "QQQ"],
            url="",
        ),
        NewsItem(
            headline="NVDA beats earnings estimates by 12%",
            summary="Nvidia reports record data center revenue driven by AI demand.",
            source="Bloomberg",
            published_at="07:05 ET",
            symbols=["NVDA"],
            url="",
        ),
        NewsItem(
            headline="Consumer confidence index rises for third straight month",
            summary="Conference Board survey shows improved household spending outlook.",
            source="WSJ",
            published_at="06:45 ET",
            symbols=["SPY"],
            url="",
        ),
    ]


# ─────────────────────────────────────────────────────────────────────────────
# 1. config.py
# ─────────────────────────────────────────────────────────────────────────────

class TestConfig(unittest.TestCase):

    def test_from_env_defaults(self):
        from config import Config
        cfg = Config.from_env()
        self.assertEqual(cfg.alpaca_api_key, "test_key")
        self.assertTrue(cfg.paper_trading)
        self.assertIn("paper-api", cfg.alpaca_base_url)
        self.assertEqual(cfg.min_confidence, 0.65)

    def test_paper_false(self):
        from config import Config
        with patch.dict(os.environ, {"PAPER_TRADING": "false"}):
            cfg = Config.from_env()
            self.assertFalse(cfg.paper_trading)
            self.assertNotIn("paper", cfg.alpaca_base_url)

    def test_custom_risk_limits(self):
        from config import Config
        with patch.dict(os.environ, {
            "MAX_POSITION_VALUE": "10000",
            "MAX_CONTRACTS_PER_TRADE": "3",
            "MIN_CONFIDENCE": "0.75",
            "MAX_VIX": "25",
        }):
            cfg = Config.from_env()
            self.assertEqual(cfg.max_position_value, 10000.0)
            self.assertEqual(cfg.max_contracts_per_trade, 3)
            self.assertEqual(cfg.min_confidence, 0.75)
            self.assertEqual(cfg.max_vix, 25.0)

    def test_missing_key_raises(self):
        from config import Config
        env = {k: v for k, v in os.environ.items()}
        env.pop("ALPACA_API_KEY", None)
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(KeyError):
                Config.from_env()


# ─────────────────────────────────────────────────────────────────────────────
# 2. llm/prompts.py — TradeDecision model
# ─────────────────────────────────────────────────────────────────────────────

class TestTradeDecision(unittest.TestCase):

    def _buy_call(self, **kw):
        from llm.prompts import TradeDecision
        defaults = dict(
            action="buy_call",
            expiration="2026-05-31",
            strike=582.0,
            quantity=2,
            order_type="market",
            limit_price=None,
            close_symbol=None,
            reasoning="Bullish momentum, NVDA strength",
            confidence=0.72,
            market_outlook="bullish",
        )
        defaults.update(kw)
        return TradeDecision(**defaults)

    def test_valid_buy_call(self):
        d = self._buy_call()
        self.assertEqual(d.action, "buy_call")
        self.assertEqual(d.strike, 582.0)
        self.assertEqual(d.quantity, 2)

    def test_valid_hold(self):
        from llm.prompts import TradeDecision
        d = TradeDecision(
            action="hold",
            reasoning="No clear directional signal",
            confidence=0.45,
            market_outlook="neutral",
        )
        self.assertEqual(d.action, "hold")
        self.assertIsNone(d.strike)

    def test_confidence_clamped_above_1(self):
        d = self._buy_call(confidence=1.5)
        self.assertEqual(d.confidence, 1.0)

    def test_confidence_clamped_below_0(self):
        d = self._buy_call(confidence=-0.3)
        self.assertEqual(d.confidence, 0.0)

    def test_quantity_clamped_to_5(self):
        d = self._buy_call(quantity=99)
        self.assertEqual(d.quantity, 5)

    def test_quantity_clamped_minimum_1(self):
        d = self._buy_call(quantity=0)
        self.assertEqual(d.quantity, 1)

    def test_valid_sell_to_close(self):
        from llm.prompts import TradeDecision
        d = TradeDecision(
            action="sell_to_close",
            close_symbol="SPY260531C00582000",
            reasoning="Hit 35% gain target",
            confidence=0.90,
            market_outlook="neutral",
        )
        self.assertEqual(d.action, "sell_to_close")
        self.assertEqual(d.close_symbol, "SPY260531C00582000")

    def test_invalid_action_raises(self):
        from llm.prompts import TradeDecision
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            TradeDecision(
                action="buy_straddle",
                reasoning="test",
                confidence=0.7,
                market_outlook="bullish",
            )

    def test_invalid_outlook_raises(self):
        from llm.prompts import TradeDecision
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            TradeDecision(
                action="hold",
                reasoning="test",
                confidence=0.5,
                market_outlook="sideways",
            )


# ─────────────────────────────────────────────────────────────────────────────
# 3. data/options.py — OCC symbol parser + expiry logic
# ─────────────────────────────────────────────────────────────────────────────

class TestOCCParser(unittest.TestCase):

    def _parse(self, sym):
        from data.options import _parse_occ
        return _parse_occ(sym)

    def test_call_parsing(self):
        result = self._parse("SPY260531C00582000")
        self.assertIsNotNone(result)
        opt_type, expiration, strike = result
        self.assertEqual(opt_type, "call")
        self.assertEqual(expiration, "2026-05-31")
        self.assertEqual(strike, 582.0)

    def test_put_parsing(self):
        result = self._parse("SPY260531P00580000")
        opt_type, expiration, strike = result
        self.assertEqual(opt_type, "put")
        self.assertEqual(strike, 580.0)

    def test_fractional_strike(self):
        result = self._parse("SPY260531C00582500")
        _, _, strike = result
        self.assertAlmostEqual(strike, 582.5)

    def test_high_strike(self):
        result = self._parse("SPY261231C01000000")
        _, _, strike = result
        self.assertEqual(strike, 1000.0)

    def test_invalid_symbol_returns_none(self):
        from data.options import _parse_occ
        self.assertIsNone(_parse_occ("NOTANOCC"))
        self.assertIsNone(_parse_occ(""))
        self.assertIsNone(_parse_occ("AAPL"))

    def test_expiry_logic_returns_future_date(self):
        from data.options import _next_spy_expiry
        expiry = _next_spy_expiry(min_dte=4, max_dte=14)
        self.assertGreater(expiry, date.today())

    def test_expiry_is_mwf(self):
        from data.options import _next_spy_expiry
        expiry = _next_spy_expiry(min_dte=1, max_dte=14)
        # 0=Mon, 2=Wed, 4=Fri
        self.assertIn(expiry.weekday(), {0, 2, 4},
                      f"{expiry} is a {expiry.strftime('%A')}, not Mon/Wed/Fri")

    def test_expiry_min_dte_respected(self):
        from data.options import _next_spy_expiry
        expiry = _next_spy_expiry(min_dte=5, max_dte=14)
        dte = (expiry - date.today()).days
        self.assertGreaterEqual(dte, 5)


# ─────────────────────────────────────────────────────────────────────────────
# 4. llm/client.py — JSON extraction (no network call)
# ─────────────────────────────────────────────────────────────────────────────

class TestLLMClientJsonExtraction(unittest.TestCase):

    def _client(self):
        from llm.client import LLMClient
        return LLMClient("localhost", 11434, "qwen3.5-latest")

    def _call_chat_json_with(self, raw_response: str) -> dict:
        client = self._client()
        with patch.object(client, "chat", return_value=raw_response):
            return client.chat_json("sys", "user")

    def test_direct_json(self):
        raw = '{"action": "hold", "reasoning": "no signal", "confidence": 0.4, "market_outlook": "neutral"}'
        result = self._call_chat_json_with(raw)
        self.assertEqual(result["action"], "hold")

    def test_json_in_markdown_fence(self):
        raw = '```json\n{"action": "buy_call", "confidence": 0.7}\n```'
        result = self._call_chat_json_with(raw)
        self.assertEqual(result["action"], "buy_call")

    def test_json_in_plain_fence(self):
        raw = '```\n{"action": "buy_put", "confidence": 0.65}\n```'
        result = self._call_chat_json_with(raw)
        self.assertEqual(result["action"], "buy_put")

    def test_json_embedded_in_prose(self):
        raw = 'Here is my decision: {"action": "hold", "confidence": 0.5} — I chose hold because...'
        result = self._call_chat_json_with(raw)
        self.assertEqual(result["action"], "hold")

    def test_invalid_json_raises(self):
        from llm.client import LLMClient
        client = self._client()
        with patch.object(client, "chat", return_value="this is not json at all"):
            with self.assertRaises(ValueError):
                client.chat_json("sys", "user")

    def test_health_check_returns_bool(self):
        client = self._client()
        # unreachable host → False
        result = client.health_check()
        self.assertIsInstance(result, bool)


# ─────────────────────────────────────────────────────────────────────────────
# 5. llm/context.py — context builder produces expected sections
# ─────────────────────────────────────────────────────────────────────────────

class TestContextBuilder(unittest.TestCase):

    def _build(self, session="open", positions=None):
        from llm.context import build_context
        return build_context(
            session,
            _mock_market(),
            _mock_options(),
            _mock_news(),
            positions or [],
        )

    def test_contains_session_header(self):
        ctx = self._build("open")
        self.assertIn("SESSION: OPEN", ctx)

    def test_close_session_header(self):
        ctx = self._build("close")
        self.assertIn("SESSION: CLOSE", ctx)

    def test_contains_spy_price(self):
        ctx = self._build()
        self.assertIn("582.5", ctx)

    def test_contains_market_data_section(self):
        ctx = self._build()
        self.assertIn("=== MARKET DATA ===", ctx)

    def test_contains_options_section(self):
        ctx = self._build()
        self.assertIn("=== OPTIONS CHAIN ===", ctx)
        self.assertIn("ATM call", ctx)
        self.assertIn("ATM put", ctx)

    def test_contains_news_section(self):
        ctx = self._build()
        self.assertIn("=== RECENT NEWS", ctx)
        self.assertIn("Fed holds rates", ctx)

    def test_contains_positions_section(self):
        ctx = self._build()
        self.assertIn("=== OPEN OPTIONS POSITIONS", ctx)

    def test_no_positions_shows_none(self):
        ctx = self._build(positions=[])
        self.assertIn("None", ctx)

    def test_open_positions_shown(self):
        pos = [_mock_position("SPY260531C00582000")]
        ctx = self._build(positions=pos)
        self.assertIn("SPY260531C00582000", ctx)

    def test_vix_proxy_shown(self):
        ctx = self._build()
        self.assertIn("14.8", ctx)

    def test_close_session_note(self):
        ctx = self._build("close")
        self.assertIn("MARKET CLOSE", ctx)

    def test_open_session_note(self):
        ctx = self._build("open")
        self.assertIn("MARKET OPEN", ctx)

    def test_occ_symbols_in_chain(self):
        ctx = self._build()
        self.assertIn("SPY260531C00582000", ctx)
        self.assertIn("SPY260531P00582000", ctx)

    def test_dte_shown(self):
        ctx = self._build()
        self.assertIn("7 DTE", ctx)

    def test_not_empty(self):
        ctx = self._build()
        self.assertGreater(len(ctx), 500)


# ─────────────────────────────────────────────────────────────────────────────
# 6. trading/risk.py — risk checker
# ─────────────────────────────────────────────────────────────────────────────

class TestRiskChecker(unittest.TestCase):

    def _cfg(self, **kw):
        from config import Config
        defaults = dict(
            alpaca_api_key="k", alpaca_secret_key="s",
            alpaca_base_url="https://paper-api.alpaca.markets",
            llm_host="localhost", llm_port=11434, llm_model="test",
            paper_trading=True,
            max_position_value=5000, max_contracts_per_trade=5,
            min_confidence=0.65, max_vix=30.0,
            max_total_positions=15, max_positions_per_symbol=3,
        )
        defaults.update(kw)
        return Config(**defaults)

    def _decision(self, **kw):
        from llm.prompts import TradeDecision
        defaults = dict(
            action="buy_call", expiration="2026-05-31", strike=582.0,
            quantity=2, order_type="market", limit_price=None,
            close_symbol=None, reasoning="test", confidence=0.72,
            market_outlook="bullish",
        )
        defaults.update(kw)
        return TradeDecision(**defaults)

    def _market(self, vix=14.8):
        m = _mock_market()
        m.vix_proxy = vix
        return m

    def _checker(self, **cfg_kw):
        from trading.risk import RiskChecker
        return RiskChecker(self._cfg(**cfg_kw))

    # ── hold always passes ──────────────────────────────────────────────────

    def test_hold_always_passes(self):
        r = self._checker().check(
            self._decision(action="hold", strike=None, expiration=None, quantity=None,
                           order_type=None, confidence=0.1),
            self._market(), [],
        )
        self.assertTrue(r["passed"])

    # ── confidence gate ─────────────────────────────────────────────────────

    def test_low_confidence_blocked(self):
        r = self._checker().check(
            self._decision(confidence=0.50), self._market(), []
        )
        self.assertFalse(r["passed"])
        self.assertIn("confidence", r["reason"])

    def test_exact_confidence_threshold_passes(self):
        r = self._checker().check(
            self._decision(confidence=0.65), self._market(), []
        )
        self.assertTrue(r["passed"])

    # ── VIX gate ────────────────────────────────────────────────────────────

    def test_high_vix_blocks_buy(self):
        r = self._checker().check(
            self._decision(confidence=0.80), self._market(vix=35.0), []
        )
        self.assertFalse(r["passed"])
        self.assertIn("VIXY", r["reason"])

    def test_vix_at_limit_passes(self):
        r = self._checker().check(
            self._decision(confidence=0.80), self._market(vix=30.0), []
        )
        self.assertTrue(r["passed"])

    def test_none_vix_does_not_block(self):
        m = self._market()
        m.vix_proxy = None
        r = self._checker().check(self._decision(), m, [])
        self.assertTrue(r["passed"])

    # ── quantity limit ───────────────────────────────────────────────────────

    def test_excess_quantity_blocked(self):
        r = self._checker(max_contracts_per_trade=3).check(
            self._decision(quantity=4), self._market(), []
        )
        self.assertFalse(r["passed"])

    def test_quantity_at_limit_passes(self):
        r = self._checker(max_contracts_per_trade=3).check(
            self._decision(quantity=3), self._market(), []
        )
        self.assertTrue(r["passed"])

    # ── no doubling up ───────────────────────────────────────────────────────

    def test_existing_call_blocks_new_call(self):
        pos = [_mock_position("SPY260531C00580000")]
        r = self._checker().check(
            self._decision(action="buy_call"), self._market(), pos
        )
        self.assertFalse(r["passed"])
        self.assertIn("call", r["reason"])

    def test_existing_put_blocks_new_put(self):
        pos = [_mock_position("SPY260531P00580000")]
        r = self._checker().check(
            self._decision(action="buy_put", market_outlook="bearish"),
            self._market(), pos,
        )
        self.assertFalse(r["passed"])
        self.assertIn("put", r["reason"])

    def test_existing_call_allows_put(self):
        pos = [_mock_position("SPY260531C00580000")]
        r = self._checker().check(
            self._decision(action="buy_put", market_outlook="bearish"),
            self._market(), pos,
        )
        self.assertTrue(r["passed"])

    # ── sell_to_close ────────────────────────────────────────────────────────

    def test_sell_to_close_valid_position(self):
        pos = [_mock_position("SPY260531C00582000")]
        d = self._decision(
            action="sell_to_close", close_symbol="SPY260531C00582000",
            strike=None, expiration=None, quantity=None, order_type=None,
        )
        r = self._checker().check(d, self._market(), pos)
        self.assertTrue(r["passed"])

    def test_sell_to_close_missing_symbol_blocked(self):
        d = self._decision(
            action="sell_to_close", close_symbol=None,
            strike=None, expiration=None, quantity=None, order_type=None,
        )
        r = self._checker().check(d, self._market(), [])
        self.assertFalse(r["passed"])

    def test_sell_to_close_wrong_symbol_blocked(self):
        pos = [_mock_position("SPY260531C00582000")]
        d = self._decision(
            action="sell_to_close", close_symbol="SPY260531C00999000",
            strike=None, expiration=None, quantity=None, order_type=None,
        )
        r = self._checker().check(d, self._market(), pos)
        self.assertFalse(r["passed"])

    # ── cost estimate gate ───────────────────────────────────────────────────

    def test_expensive_trade_blocked(self):
        # strike=600, 2 contracts, 1.5% premium = $600*0.015*100*2 = $1800
        # max_position_value=1000 should block it
        r = self._checker(max_position_value=1000).check(
            self._decision(strike=600.0, quantity=2), self._market(), []
        )
        self.assertFalse(r["passed"])
        self.assertIn("cost", r["reason"].lower())


# ─────────────────────────────────────────────────────────────────────────────
# 7. journal/logger.py
# ─────────────────────────────────────────────────────────────────────────────

class TestJournalLogger(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _logger(self):
        from journal.logger import JournalLogger
        return JournalLogger(log_dir=Path(self.tmp))

    def test_creates_log_file(self):
        logger = self._logger()
        logger.log_event("session_start", {"session": "open"})
        files = list(Path(self.tmp).glob("*.jsonl"))
        self.assertEqual(len(files), 1)

    def test_log_is_valid_jsonl(self):
        logger = self._logger()
        logger.log_event("test_event", {"key": "value", "num": 42})
        logger.log_event("another_event", {"x": [1, 2, 3]})
        files = list(Path(self.tmp).glob("*.jsonl"))
        lines = files[0].read_text().strip().splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            record = json.loads(line)
            self.assertIn("ts", record)
            self.assertIn("event", record)

    def test_event_data_persisted(self):
        logger = self._logger()
        logger.log_event("order_placed", {"order_id": "abc123", "symbol": "SPY260531C00582000"})
        files = list(Path(self.tmp).glob("*.jsonl"))
        record = json.loads(files[0].read_text().strip())
        self.assertEqual(record["event"], "order_placed")
        self.assertEqual(record["order_id"], "abc123")
        self.assertEqual(record["symbol"], "SPY260531C00582000")

    def test_multiple_events_appended(self):
        logger = self._logger()
        for i in range(5):
            logger.log_event("tick", {"i": i})
        files = list(Path(self.tmp).glob("*.jsonl"))
        lines = files[0].read_text().strip().splitlines()
        self.assertEqual(len(lines), 5)

    def test_log_event_no_data(self):
        logger = self._logger()
        logger.log_event("heartbeat")
        files = list(Path(self.tmp).glob("*.jsonl"))
        record = json.loads(files[0].read_text().strip())
        self.assertEqual(record["event"], "heartbeat")

    def test_timestamps_are_iso_format(self):
        logger = self._logger()
        logger.log_event("test")
        files = list(Path(self.tmp).glob("*.jsonl"))
        record = json.loads(files[0].read_text().strip())
        ts = record["ts"]
        # Should parse as ISO datetime
        datetime.fromisoformat(ts)

    def test_filename_contains_date(self):
        logger = self._logger()
        logger.log_event("x")
        files = list(Path(self.tmp).glob("*.jsonl"))
        today = datetime.now().strftime("%Y-%m-%d")
        self.assertIn(today, files[0].name)


# ─────────────────────────────────────────────────────────────────────────────
# 8. End-to-end pipeline (all internal — no Alpaca, no LLM network call)
# ─────────────────────────────────────────────────────────────────────────────

class TestEndToEndPipeline(unittest.TestCase):
    """Exercises the full session logic path using stubs for all external calls."""

    def _run_session(self, session: str, llm_raw: dict, positions=None, vix=14.8):
        """
        Runs the core session logic (data → context → LLM → risk → decision)
        without importing main.py's scheduler or touching any live API.
        """
        from config import Config
        from llm.context import build_context
        from llm.prompts import SYSTEM_PROMPT, TradeDecision
        from trading.risk import RiskChecker

        cfg = Config(
            alpaca_api_key="k", alpaca_secret_key="s",
            alpaca_base_url="https://paper-api.alpaca.markets",
            llm_host="localhost", llm_port=11434, llm_model="test",
            paper_trading=True,
            max_position_value=5000, max_contracts_per_trade=5,
            min_confidence=0.65, max_vix=30.0,
            max_total_positions=15, max_positions_per_symbol=3,
        )

        market = _mock_market()
        market.vix_proxy = vix
        options = _mock_options()
        news = _mock_news()
        pos = positions or []

        prompt = build_context(session, market, options, news, pos)
        self.assertGreater(len(prompt), 100)

        decision = TradeDecision(**llm_raw)
        risk = RiskChecker(cfg)
        result = risk.check(decision, market, pos)
        return decision, result, prompt

    def test_bullish_open_session_passes(self):
        decision, risk_result, prompt = self._run_session("open", {
            "action": "buy_call",
            "expiration": "2026-05-31",
            "strike": 582.0,
            "quantity": 2,
            "order_type": "market",
            "limit_price": None,
            "close_symbol": None,
            "reasoning": "Strong momentum + NVDA beat",
            "confidence": 0.75,
            "market_outlook": "bullish",
        })
        self.assertEqual(decision.action, "buy_call")
        self.assertTrue(risk_result["passed"])
        self.assertIn("SESSION: OPEN", prompt)

    def test_low_confidence_hold_passes(self):
        decision, risk_result, _ = self._run_session("open", {
            "action": "hold",
            "reasoning": "Mixed signals, no edge",
            "confidence": 0.45,
            "market_outlook": "neutral",
        })
        self.assertEqual(decision.action, "hold")
        self.assertTrue(risk_result["passed"])

    def test_high_vix_buy_blocked(self):
        _, risk_result, _ = self._run_session("open", {
            "action": "buy_call",
            "expiration": "2026-05-31",
            "strike": 582.0,
            "quantity": 1,
            "order_type": "market",
            "limit_price": None,
            "close_symbol": None,
            "reasoning": "Testing VIX gate",
            "confidence": 0.80,
            "market_outlook": "bullish",
        }, vix=35.0)
        self.assertFalse(risk_result["passed"])

    def test_sell_to_close_open_position(self):
        pos = [_mock_position("SPY260531C00582000")]
        decision, risk_result, _ = self._run_session("close", {
            "action": "sell_to_close",
            "close_symbol": "SPY260531C00582000",
            "reasoning": "Taking 30% profit at close",
            "confidence": 0.88,
            "market_outlook": "neutral",
        }, positions=pos)
        self.assertEqual(decision.action, "sell_to_close")
        self.assertTrue(risk_result["passed"])

    def test_close_session_prompt_contains_note(self):
        _, _, prompt = self._run_session("close", {
            "action": "hold", "reasoning": "r", "confidence": 0.5, "market_outlook": "neutral"
        })
        self.assertIn("MARKET CLOSE", prompt)


# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    test_classes = [
        TestConfig,
        TestTradeDecision,
        TestOCCParser,
        TestLLMClientJsonExtraction,
        TestContextBuilder,
        TestRiskChecker,
        TestJournalLogger,
        TestEndToEndPipeline,
    ]

    for cls in test_classes:
        suite.addTests(loader.loadTestsFromTestCase(cls))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
