"""Errors raised by domain models."""


class DomainValidationError(ValueError):
    """A domain object was given values that violate its contract."""


class InvalidOrderTransitionError(DomainValidationError):
    """An order was asked to move to a state it cannot reach."""
