from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class StrategyConfig:
    name: str
    dte_min: int
    dte_max: int
    confidence_threshold: float
    max_contracts: int
    max_open_positions: int
    description: str


SHORT = StrategyConfig(
    name="short",
    dte_min=1,
    dte_max=3,
    confidence_threshold=0.72,
    max_contracts=3,
    max_open_positions=1,
    description="0-3 DTE momentum plays — high theta decay, require strong conviction",
)

MEDIUM = StrategyConfig(
    name="medium",
    dte_min=4,
    dte_max=14,
    confidence_threshold=0.60,
    max_contracts=8,
    max_open_positions=2,
    description="4-14 DTE weekly directional trades — core strategy",
)

LONG = StrategyConfig(
    name="long",
    dte_min=15,
    dte_max=45,
    confidence_threshold=0.55,
    max_contracts=5,
    max_open_positions=2,
    description="15-45 DTE macro thesis trades — monthly options, trend following",
)

STRATEGIES: list[StrategyConfig] = [SHORT, MEDIUM, LONG]
