"""Session VWAP, approximated because spot gold has no central traded volume."""

from datetime import datetime
from decimal import Decimal

from core.domain.errors import DomainValidationError
from core.domain.validation import require_positive, to_utc
from core.market_data.sessions import Session, session_at


class SessionVwap:
    """The average BID since 17:00 New York time, with every tick counted once.

    Feed it either ticks or completed bars, never both. Both give the same result, because
    sessions start exactly on a candle boundary.
    """

    def __init__(self) -> None:
        self._session: Session | None = None
        self._last: datetime | None = None
        self._total = Decimal(0)
        self._count = 0

    def add(self, moment: datetime, bid_total: Decimal, tick_count: int = 1) -> None:
        """Include ticks. For a bar, pass its open time, bid_total and tick_count."""
        moment = to_utc("moment", moment)
        require_positive("bid_total", bid_total)
        if tick_count < 1:
            raise DomainValidationError("tick_count must be at least 1")
        if self._last is not None and moment < self._last:
            raise ValueError("time must not go backwards")
        self._last = moment
        if self._session is None or not self._session.contains(moment):
            self._session = session_at(moment)
            self._total, self._count = Decimal(0), 0
        self._total += bid_total
        self._count += tick_count

    def value_at(self, moment: datetime) -> Decimal | None:
        """Return the VWAP, or None if the session at this moment has no ticks yet."""
        moment = to_utc("moment", moment)
        if self._last is not None and moment < self._last:
            raise ValueError("VWAP already contains later data")
        if self._session is None or not self._session.contains(moment):
            return None
        return self._total / self._count
