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
]
