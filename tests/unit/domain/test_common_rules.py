"""Rules every domain model must follow."""

import dataclasses
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from core.domain.errors import DomainValidationError
from tests import factories as make

Factory = Callable[..., Any]

ALL_MODELS: list[Factory] = [
    make.tick,
    make.candle,
    make.instrument,
    make.signal,
    make.strategy_result,
    make.risk_decision,
    make.risk_limits,
    make.execution_costs,
    make.kill_switch,
    make.risk_state,
    make.open_trade,
    make.closed_trade,
    make.order_request,
    make.order,
    make.fill,
    make.position,
    make.account,
    make.spread_stats,
    make.bar,
    make.timeframe_features,
    make.market_features,
    make.quality_limits,
]


def fields_holding(kind: type) -> list[Any]:
    return [
        pytest.param(factory, field.name, id=f"{factory.__name__}.{field.name}")
        for factory in ALL_MODELS
        for field in dataclasses.fields(factory())
        if isinstance(getattr(factory(), field.name), kind)
    ]


@pytest.mark.parametrize("factory", ALL_MODELS)
def test_models_are_immutable_and_compare_by_value(factory: Factory) -> None:
    model = factory()
    assert model == factory()
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(model, dataclasses.fields(model)[0].name, "changed")


@pytest.mark.parametrize(("factory", "field"), fields_holding(Decimal))
@pytest.mark.parametrize(
    "bad", [1.5, 1, "1", Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")], ids=repr
)
def test_financial_fields_accept_only_finite_decimals(
    factory: Factory, field: str, bad: object
) -> None:
    with pytest.raises(DomainValidationError, match=field):
        factory(**{field: bad})


@pytest.mark.parametrize(("factory", "field"), fields_holding(datetime))
def test_timestamps_must_be_aware(factory: Factory, field: str) -> None:
    with pytest.raises(DomainValidationError, match=f"{field} must be timezone-aware"):
        factory(**{field: make.NOW.replace(tzinfo=None)})


@pytest.mark.parametrize(("factory", "field"), fields_holding(datetime))
def test_timestamps_are_normalised_to_utc(factory: Factory, field: str) -> None:
    original = getattr(factory(), field)
    local = original.astimezone(timezone(timedelta(hours=2)))
    stored = getattr(factory(**{field: local}), field)
    assert stored == original
    assert stored.tzinfo is UTC


@pytest.mark.parametrize(("factory", "field"), fields_holding(str))
def test_text_and_enum_fields_reject_arbitrary_values(factory: Factory, field: str) -> None:
    with pytest.raises(DomainValidationError):
        factory(**{field: ""})
