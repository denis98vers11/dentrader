import pytest

from tests.contract.broker_contract import BrokerAdapterContract, BrokerHarness
from tests.contract.reference_broker import ReferenceBroker, ReferenceHarness


class TestReferenceBroker(BrokerAdapterContract):
    @pytest.fixture
    def harness(self) -> BrokerHarness:
        return ReferenceHarness(ReferenceBroker())
