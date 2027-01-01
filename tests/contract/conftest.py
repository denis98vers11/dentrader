import pytest

# Gives the shared suite the same detailed assertion messages as ordinary test modules.
pytest.register_assert_rewrite("tests.contract.broker_contract")
