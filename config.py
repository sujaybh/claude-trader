from __future__ import annotations
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    alpaca_api_key: str
    alpaca_secret_key: str
    alpaca_base_url: str
    llm_host: str
    llm_port: int
    llm_model: str
    paper_trading: bool
    max_position_value: float
    max_contracts_per_trade: int
    min_confidence: float
    max_vix: float
    # Multi-symbol portfolio caps
    max_total_positions: int = 15
    max_positions_per_symbol: int = 3
    # Comma-separated subset of UNIVERSE tickers to trade; empty = all enabled
    trade_universe: list[str] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> Config:
        paper = os.environ.get("PAPER_TRADING", "true").lower() == "true"
        return cls(
            alpaca_api_key=os.environ["ALPACA_API_KEY"],
            alpaca_secret_key=os.environ["ALPACA_SECRET_KEY"],
            alpaca_base_url=(
                "https://paper-api.alpaca.markets" if paper
                else "https://api.alpaca.markets"
            ),
            llm_host=os.environ.get("LLM_HOST", "localhost"),
            llm_port=int(os.environ.get("LLM_PORT", "11434")),
            llm_model=os.environ.get("LLM_MODEL", "qwen3.5-latest"),
            paper_trading=paper,
            max_position_value=float(os.environ.get("MAX_POSITION_VALUE", "5000")),
            max_contracts_per_trade=int(os.environ.get("MAX_CONTRACTS_PER_TRADE", "5")),
            min_confidence=float(os.environ.get("MIN_CONFIDENCE", "0.65")),
            max_vix=float(os.environ.get("MAX_VIX", "30.0")),
            max_total_positions=int(os.environ.get("MAX_TOTAL_POSITIONS", "15")),
            max_positions_per_symbol=int(os.environ.get("MAX_POSITIONS_PER_SYMBOL", "3")),
            trade_universe=[
                t.strip() for t in os.environ.get("TRADE_UNIVERSE", "").split(",")
                if t.strip()
            ],
        )
