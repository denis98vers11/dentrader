from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.errors import DomainValidationError
from tests import factories as make


@pytest.mark.parametrize(
    "bad",
    [
        {"stale_after": timedelta(0)},
        {"stale_after": 5},
        {"stale_after": timedelta(minutes=6)},
        {"unexpected_gap": timedelta(hours=1, seconds=1)},
        {"maximum_spread": D(0)},
        {"maximum_tick_move": D("0.11")},
        {"maximum_rejected_rows": D(0)},
    ],
)
def test_invalid_limits_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.quality_limits(**bad)


def test_ceilings_are_inclusive() -> None:
    make.quality_limits(
        stale_after=timedelta(hours=1),
        unexpected_gap=timedelta(hours=1),
        maximum_tick_move=D("0.10"),
        maximum_rejected_rows=D("0.10"),
    )
