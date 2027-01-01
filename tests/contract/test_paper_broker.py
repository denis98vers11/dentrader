from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D

import pytest

from adapters.brokers.paper import FillModel, FullFill, LimitedFill, PaperBroker
from core.domain.market import MarketTick
from tests import factories as make
from tests.contract.broker_contract import BrokerAdapterContract, BrokerHarness


class PaperHarness:
    def __init__(self, broker: PaperBroker) -> None:
        self.broker = broker
        self.latest = make.tick()

    async def publish(self, tick: MarketTick) -> None:
        self.latest = tick
        self.broker.process_tick(tick)

    async def fill_open_orders(self) -> None:
        # Enough ticks for the limited model to finish the largest order in the suite.
        for _ in range(5):
            tick = replace(
                self.latest,
                tick_id=f"{self.latest.tick_id}+",
                timestamp=self.latest.timestamp + timedelta(seconds=1),
            )
            await self.publish(tick)


class TestPaperBroker(BrokerAdapterContract):
    @pytest.fixture(params=[FullFill(), LimitedFill(D("0.04"))], ids=["full", "partial"])
    def harness(self, request: pytest.FixtureRequest) -> BrokerHarness:
        fill_model: FillModel = request.param
        return PaperHarness(make.paper_broker(fill_model=fill_model))
