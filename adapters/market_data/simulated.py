"""Invented prices for trying out the application without a data provider."""

import asyncio
import random
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from decimal import Decimal

from core.domain.market import MarketTick
from core.domain.validation import require_text, to_utc
from core.market_data.sessions import is_market_open

_CENT = Decimal("0.01")
_MINUTE = timedelta(minutes=1)


class SimulatedTicks:
    """Implements LiveTickSource with a random walk of one tick per simulated second.

    speed is how many simulated seconds pass per real second. Times when the market is closed are
    skipped, so this also works at the weekend.
    """

    name = "simulated"
    is_simulated = True

    def __init__(
        self,
        *,
        symbol: str,
        start: datetime,
        speed: float = 1.0,
        price: Decimal = Decimal("2000.00"),
        seed: int | None = None,
    ) -> None:
        require_text("symbol", symbol)
        if not 0 < speed <= 1000:
            raise ValueError("speed must be above 0 and at most 1000")
        self._symbol = symbol
        self._now = to_utc("start", start)
        self._speed = speed
        self._price = float(price)
        self._random = random.Random(seed)

    async def ticks(self) -> AsyncIterator[MarketTick]:
        drift, left = 0.0, 0
        # Short pauses are inaccurate, so a fast simulation sends several ticks after each.
        batch = max(1, round(self._speed / 20))
        while True:
            for _ in range(batch):
                if left == 0:
                    # Calm, trending and wild phases, so that the strategies find something.
                    drift = self._random.choice((-0.02, -0.01, 0.0, 0.0, 0.01, 0.02))
                    left = self._random.randint(600, 3600)
                left -= 1
                self._price = max(self._price + self._random.gauss(drift, 0.12), 100.0)
                yield self._tick()
            await asyncio.sleep(batch / self._speed)

    def _tick(self) -> MarketTick:
        self._now += timedelta(seconds=1)
        while not is_market_open(self._now):
            self._now = self._now.replace(second=0, microsecond=0) + _MINUTE
        bid = Decimal(self._price).quantize(_CENT)
        return MarketTick(
            tick_id=f"simulated-{self._now.isoformat()}",
            symbol=self._symbol,
            timestamp=self._now,
            bid=bid,
            ask=bid + Decimal("0.25"),
            source=self.name,
        )
