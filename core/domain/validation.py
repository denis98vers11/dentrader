"""Field checks shared by the domain models.

Type hints are not enforced at runtime, so these also reject wrong types. In particular a
float is never accepted as a financial value.
"""

import math
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum

from core.domain.errors import DomainValidationError

ZERO = Decimal(0)


def require_text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value or value != value.strip():
        raise DomainValidationError(f"{name} must be non-empty text without surrounding spaces")


def require_enum(name: str, value: object, enum_type: type[Enum]) -> None:
    if not isinstance(value, enum_type):
        raise DomainValidationError(f"{name} must be a {enum_type.__name__}, got {value!r}")


def require_bool(name: str, value: object) -> None:
    if not isinstance(value, bool):
        raise DomainValidationError(f"{name} must be a bool, got {value!r}")


def require_decimal(name: str, value: object) -> None:
    if not isinstance(value, Decimal):
        raise DomainValidationError(f"{name} must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise DomainValidationError(f"{name} must be finite, got {value}")


def require_positive(name: str, value: Decimal) -> None:
    require_decimal(name, value)
    if value <= ZERO:
        raise DomainValidationError(f"{name} must be positive, got {value}")


def require_non_negative(name: str, value: Decimal) -> None:
    require_decimal(name, value)
    if value < ZERO:
        raise DomainValidationError(f"{name} must not be negative, got {value}")


def require_confidence(name: str, value: object) -> None:
    """Confidence is a statistical score, so it is a float; it is not a probability."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise DomainValidationError(f"{name} must be a number, got {type(value).__name__}")
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise DomainValidationError(f"{name} must be between 0 and 1, got {value}")


def require_finite_float(name: str, value: object) -> None:
    """For statistics only. Decimals are rejected so that money never mixes with them."""
    if not isinstance(value, float):
        raise DomainValidationError(f"{name} must be a float, got {type(value).__name__}")
    if not math.isfinite(value):
        raise DomainValidationError(f"{name} must be finite, got {value}")


def to_utc(name: str, value: object) -> datetime:
    """Return the same instant in UTC, rejecting timestamps without a timezone."""
    if not isinstance(value, datetime):
        raise DomainValidationError(f"{name} must be a datetime, got {type(value).__name__}")
    if value.utcoffset() is None:
        raise DomainValidationError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)
