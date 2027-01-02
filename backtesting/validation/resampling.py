"""Asks how much of a result depends on the luck of which trades came, and in which order."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

import numpy as np

from core.domain.errors import DomainValidationError


@dataclass(frozen=True, slots=True, kw_only=True)
class ResamplingResult:
    """Each range holds the 5th, 50th and 95th percentile, in the account currency.

    loss_share is the share of runs that ended at or below zero.
    """

    runs: int
    net_profit: tuple[float, float, float]
    maximum_drawdown: tuple[float, float, float]
    loss_share: float


def resample_trades(
    results: Sequence[Decimal], *, runs: int = 2000, seed: int = 1
) -> ResamplingResult:
    """Draw as many trades as there are, with repetition, and repeat that many times.

    Trades are treated as independent and sizes as fixed. Real losses come in groups, so the true
    drawdowns are likely to be larger.
    """
    if not results or runs < 1:
        raise DomainValidationError("resampling needs at least one trade and one run")
    values = np.array([float(value) for value in results])
    random = np.random.default_rng(seed)
    profits, drawdowns = np.empty(runs), np.empty(runs)
    for index in range(runs):
        path = np.cumsum(random.choice(values, size=len(values)))
        peaks = np.maximum(np.maximum.accumulate(path), 0.0)
        profits[index], drawdowns[index] = path[-1], np.max(peaks - path)
    return ResamplingResult(
        runs=runs,
        net_profit=_range(profits),
        maximum_drawdown=_range(drawdowns),
        loss_share=float(np.mean(profits <= 0)),
    )


def _range(values: "np.typing.NDArray[np.float64]") -> tuple[float, float, float]:
    low, middle, high = np.percentile(values, [5, 50, 95])
    return float(low), float(middle), float(high)
