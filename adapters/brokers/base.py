"""The adapter interface, re-exported at the path named in the specification.

It is defined in core so that core never depends on adapters (ADR 0001).
"""

from core.execution.broker import BrokerAdapter

__all__ = ["BrokerAdapter"]
