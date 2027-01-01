from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.enums import Side
from core.domain.errors import DomainValidationError
from tests import factories as make


@pytest.mark.parametrize(
    ("side", "exit_price", "expected"),
    [
        (Side.BUY, D("2003"), D("30")),
        (Side.BUY, D("1998"), D("-20")),
        (Side.SELL, D("1998"), D("20")),
        (Side.SELL, D("2003"), D("-30")),
    ],
)
def test_pnl(side: Side, exit_price: D, expected: D) -> None:
    position = make.position(side=side, stop_loss=None, take_profit=None)
    assert position.pnl_at(exit_price, contract_size=D("100")) == expected


@pytest.mark.parametrize(
    "bad",
    [
        {"quantity": D(0)},
        {"average_entry_price": D(0)},
        {"updated_at": make.NOW - timedelta(seconds=1)},
        {"stop_loss": D("2020")},
    ],
)
def test_invalid_positions_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.position(**bad)


def test_account_may_be_negative_but_used_margin_may_not() -> None:
    assert make.account(balance=D("-5"), equity=D("-5"), margin_available=D("-5")).equity == -5
    with pytest.raises(DomainValidationError, match="margin_used"):
        make.account(margin_used=D("-1"))
