from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class UniverseSymbol:
    ticker: str
    expiry_schedule: str             # "mwf" | "weekly" | "monthly"
    strike_radius_pct: float         # e.g. 0.015 = ±1.5% of underlying price
    sector_etfs: tuple[str, ...] = ()   # ETFs for news/macro context
    peers: tuple[str, ...] = ()         # peer tickers for correlated news
    skip_strategies: tuple[str, ...] = ()  # strategies to skip (e.g. illiquid 1-DTE)
    enabled: bool = True


# ── Universe definitions ───────────────────────────────────────────────────────
#
# strike_radius_pct calibration (approximate):
#   SPY  ~$745  → 1.1% ≈ $8  (matches former MEDIUM absolute radius)
#   SOXX ~$230  → 2.0% ≈ $5
#   SMH  ~$230  → 2.0% ≈ $5
#   NVDA ~$135  → 3.0% ≈ $4
#   AMD  ~$110  → 3.0% ≈ $3
#   TSM  ~$180  → 2.5% ≈ $4
#   QCOM ~$150  → 2.5% ≈ $4
#   AVGO ~$200  → 2.0% ≈ $4
#   MU   ~$100  → 3.0% ≈ $3
#   AMAT ~$170  → 2.5% ≈ $4
#   LRCX ~$85   → 4.0% ≈ $3
#   INTC ~$22   → 6.0% ≈ $1  (very cheap stock, wide pct needed)

UNIVERSE: list[UniverseSymbol] = [
    # ── Broad market index ────────────────────────────────────────────────────
    UniverseSymbol(
        ticker="SPY",
        expiry_schedule="mwf",
        strike_radius_pct=0.011,
        sector_etfs=(),
        peers=("QQQ", "IWM", "DIA"),
        skip_strategies=(),
        enabled=True,
    ),

    # ── Semiconductor ETFs ─────────────────────────────────────────────────────
    UniverseSymbol(
        ticker="SOXX",
        expiry_schedule="weekly",
        strike_radius_pct=0.020,
        sector_etfs=(),
        peers=("SMH", "NVDA", "AMD", "AVGO"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="SMH",
        expiry_schedule="weekly",
        strike_radius_pct=0.020,
        sector_etfs=(),
        peers=("SOXX", "NVDA", "AMD", "AVGO"),
        skip_strategies=("short",),
        enabled=True,
    ),

    # ── Semiconductor stocks ───────────────────────────────────────────────────
    UniverseSymbol(
        ticker="NVDA",
        expiry_schedule="weekly",
        strike_radius_pct=0.030,
        sector_etfs=("SOXX", "SMH"),
        peers=("AMD", "AVGO", "INTC"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="AMD",
        expiry_schedule="weekly",
        strike_radius_pct=0.030,
        sector_etfs=("SOXX", "SMH"),
        peers=("NVDA", "INTC"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="AVGO",
        expiry_schedule="weekly",
        strike_radius_pct=0.020,
        sector_etfs=("SOXX", "SMH"),
        peers=("NVDA", "QCOM", "MRVL"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="TSM",
        expiry_schedule="weekly",
        strike_radius_pct=0.025,
        sector_etfs=("SOXX", "SMH"),
        peers=("NVDA", "AMD", "INTC"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="QCOM",
        expiry_schedule="weekly",
        strike_radius_pct=0.025,
        sector_etfs=("SOXX", "SMH"),
        peers=("AVGO", "MRVL", "AMD"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="MU",
        expiry_schedule="weekly",
        strike_radius_pct=0.030,
        sector_etfs=("SOXX", "SMH"),
        peers=("NVDA", "INTC", "WDC"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="AMAT",
        expiry_schedule="weekly",
        strike_radius_pct=0.025,
        sector_etfs=("SOXX", "SMH"),
        peers=("LRCX", "KLAC", "ASML"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="LRCX",
        expiry_schedule="weekly",
        strike_radius_pct=0.040,
        sector_etfs=("SOXX", "SMH"),
        peers=("AMAT", "KLAC", "ASML"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="INTC",
        expiry_schedule="weekly",
        strike_radius_pct=0.060,
        sector_etfs=("SOXX", "SMH"),
        peers=("AMD", "NVDA", "TSM"),
        skip_strategies=("short",),
        enabled=True,
    ),

    # ── New additions ──────────────────────────────────────────────────────────
    UniverseSymbol(
        ticker="MRVL",
        expiry_schedule="weekly",
        strike_radius_pct=0.025,
        sector_etfs=("SOXX", "SMH"),
        peers=("AVGO", "QCOM", "NVDA", "ARM"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="ARM",
        expiry_schedule="weekly",
        strike_radius_pct=0.025,
        sector_etfs=("SOXX", "SMH"),
        peers=("NVDA", "AMD", "QCOM", "MRVL"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="KLAC",
        expiry_schedule="weekly",
        strike_radius_pct=0.020,
        sector_etfs=("SOXX", "SMH"),
        peers=("AMAT", "LRCX"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="CDNS",
        expiry_schedule="weekly",
        strike_radius_pct=0.020,
        sector_etfs=("SOXX", "SMH"),
        peers=("MRVL", "NVDA"),
        skip_strategies=("short",),
        enabled=True,
    ),
    UniverseSymbol(
        ticker="ON",
        expiry_schedule="weekly",
        strike_radius_pct=0.030,
        sector_etfs=("SOXX", "SMH"),
        peers=("NVDA", "AMD"),
        skip_strategies=("short",),
        enabled=True,
    ),

    # ── 50-ticker expansion (added 2026-07-09) ─────────────────────────────────
    # Rationale: give the event-gated arms (8 Sniper, 9 Time Traveler) ~3x the
    # earnings/event density and the menu arms (2, 10) richer candidate slates,
    # WITHOUT touching Arm 0's cost — Arm 0 stays on its 8-ticker diet via
    # .env TRADE_UNIVERSE (step1.py/step3.py restrict to it; freeze fetches ALL
    # enabled names). Every name here is chosen for OPTIONS liquidity so the
    # tradeability gate (spread/mid<=12%, bid>=$0.20) rarely rejects it. sector_etfs
    # is set to an ETF that is itself in the universe (QQQ / SOXX / SMH) so the
    # screener's sector-relative-strength benchmark actually resolves.
    # NOTE: the run2 backtest snapshots cover only the original 17 tickers — a
    # *historical* backtest of these 33 needs the Feb-Jun dataset rebuilt for them
    # (the Time Machine bulk build). Until then, expansion is validated FORWARD on
    # live paper. See experiments/design/STAGE0_FORWARD_TEST.md.

    # Broad-market index ETFs (very liquid; QQQ mirrors SPY's all-strategy profile)
    UniverseSymbol(ticker="QQQ", expiry_schedule="mwf", strike_radius_pct=0.012,
                   peers=("SPY", "IWM", "DIA")),
    UniverseSymbol(ticker="IWM", expiry_schedule="mwf", strike_radius_pct=0.020,
                   peers=("SPY", "QQQ", "DIA"), skip_strategies=("short",)),
    UniverseSymbol(ticker="DIA", expiry_schedule="mwf", strike_radius_pct=0.015,
                   peers=("SPY", "QQQ", "IWM"), skip_strategies=("short",)),

    # Megacap tech (deepest single-name options books in the market; QQQ benchmark)
    UniverseSymbol(ticker="AAPL", expiry_schedule="weekly", strike_radius_pct=0.020,
                   sector_etfs=("QQQ",), peers=("MSFT", "GOOGL", "META"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="MSFT", expiry_schedule="weekly", strike_radius_pct=0.015,
                   sector_etfs=("QQQ",), peers=("AAPL", "GOOGL", "AMZN"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="GOOGL", expiry_schedule="weekly", strike_radius_pct=0.020,
                   sector_etfs=("QQQ",), peers=("META", "MSFT", "AMZN"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="META", expiry_schedule="weekly", strike_radius_pct=0.020,
                   sector_etfs=("QQQ",), peers=("GOOGL", "AMZN", "NFLX"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="AMZN", expiry_schedule="weekly", strike_radius_pct=0.020,
                   sector_etfs=("QQQ",), peers=("MSFT", "GOOGL", "META"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="TSLA", expiry_schedule="weekly", strike_radius_pct=0.040,
                   sector_etfs=("QQQ",), peers=("NVDA", "AMD", "META"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="NFLX", expiry_schedule="weekly", strike_radius_pct=0.015,
                   sector_etfs=("QQQ",), peers=("META", "GOOGL", "AMZN"),
                   skip_strategies=("short",)),

    # More liquid semiconductors (SOXX/SMH benchmark)
    UniverseSymbol(ticker="TXN", expiry_schedule="weekly", strike_radius_pct=0.025,
                   sector_etfs=("SOXX", "SMH"), peers=("ADI", "MCHP", "NXPI"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="ADI", expiry_schedule="weekly", strike_radius_pct=0.025,
                   sector_etfs=("SOXX", "SMH"), peers=("TXN", "MCHP", "NXPI"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="MCHP", expiry_schedule="weekly", strike_radius_pct=0.035,
                   sector_etfs=("SOXX", "SMH"), peers=("ADI", "TXN", "NXPI"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="NXPI", expiry_schedule="weekly", strike_radius_pct=0.025,
                   sector_etfs=("SOXX", "SMH"), peers=("TXN", "ADI", "MCHP"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="ASML", expiry_schedule="weekly", strike_radius_pct=0.020,
                   sector_etfs=("SOXX", "SMH"), peers=("AMAT", "LRCX", "KLAC"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="MPWR", expiry_schedule="weekly", strike_radius_pct=0.030,
                   sector_etfs=("SOXX", "SMH"), peers=("ADI", "TXN", "ON"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="TER", expiry_schedule="weekly", strike_radius_pct=0.030,
                   sector_etfs=("SOXX", "SMH"), peers=("AMAT", "LRCX", "KLAC"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="SWKS", expiry_schedule="weekly", strike_radius_pct=0.030,
                   sector_etfs=("SOXX", "SMH"), peers=("QCOM", "AVGO", "NXPI"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="GFS", expiry_schedule="weekly", strike_radius_pct=0.035,
                   sector_etfs=("SOXX", "SMH"), peers=("TSM", "INTC", "ON"),
                   skip_strategies=("short",)),

    # Storage (MU complex)
    UniverseSymbol(ticker="STX", expiry_schedule="weekly", strike_radius_pct=0.030,
                   sector_etfs=("SOXX", "SMH"), peers=("WDC", "MU"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="WDC", expiry_schedule="weekly", strike_radius_pct=0.035,
                   sector_etfs=("SOXX", "SMH"), peers=("STX", "MU"),
                   skip_strategies=("short",)),

    # AI / enterprise software & hardware (QQQ benchmark; catalyst-rich for Arm 8/9)
    UniverseSymbol(ticker="PLTR", expiry_schedule="weekly", strike_radius_pct=0.050,
                   sector_etfs=("QQQ",), peers=("SNOW", "NOW", "CRWD"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="ORCL", expiry_schedule="weekly", strike_radius_pct=0.025,
                   sector_etfs=("QQQ",), peers=("MSFT", "CRM", "NOW"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="CRM", expiry_schedule="weekly", strike_radius_pct=0.025,
                   sector_etfs=("QQQ",), peers=("NOW", "ORCL", "ADBE"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="ADBE", expiry_schedule="weekly", strike_radius_pct=0.020,
                   sector_etfs=("QQQ",), peers=("CRM", "NOW", "INTU"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="NOW", expiry_schedule="weekly", strike_radius_pct=0.020,
                   sector_etfs=("QQQ",), peers=("CRM", "ORCL", "ADBE"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="INTU", expiry_schedule="weekly", strike_radius_pct=0.020,
                   sector_etfs=("QQQ",), peers=("ADBE", "CRM", "NOW"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="DELL", expiry_schedule="weekly", strike_radius_pct=0.030,
                   sector_etfs=("QQQ",), peers=("SMCI", "NVDA", "ANET"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="SMCI", expiry_schedule="weekly", strike_radius_pct=0.050,
                   sector_etfs=("QQQ",), peers=("DELL", "NVDA", "ANET"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="ANET", expiry_schedule="weekly", strike_radius_pct=0.030,
                   sector_etfs=("QQQ",), peers=("NVDA", "AVGO", "CRWD"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="CRWD", expiry_schedule="weekly", strike_radius_pct=0.030,
                   sector_etfs=("QQQ",), peers=("PANW", "PLTR", "NOW"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="PANW", expiry_schedule="weekly", strike_radius_pct=0.025,
                   sector_etfs=("QQQ",), peers=("CRWD", "NOW", "CRM"),
                   skip_strategies=("short",)),
    UniverseSymbol(ticker="SNOW", expiry_schedule="weekly", strike_radius_pct=0.040,
                   sector_etfs=("QQQ",), peers=("PLTR", "NOW", "CRM"),
                   skip_strategies=("short",)),
]
