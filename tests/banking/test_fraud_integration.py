from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from veridian.banking.services.fraud_integration import FraudIntegrationService
from veridian.banking.transaction import Transaction


@pytest.fixture
def sample_transaction():
    tx = Transaction(
        id="tx123",
        idempotency_key="idem1",
        type=MagicMock(value="TRANSFER"),
        amount=Decimal("15000.00"),
        source_account_id="acc1",
        dest_account_id="acc2",
    )
    return tx

def test_evaluate_basic(sample_transaction):
    svc = FraudIntegrationService()
    result = svc.evaluate_transaction(sample_transaction)
    assert isinstance(result, dict)
    assert result["fraud_score"] == 0.3
    assert result["decision"] == "approve"

def test_evaluate_high_value(sample_transaction):
    sample_transaction.amount = Decimal("60000.00")
    svc = FraudIntegrationService()
    result = svc.evaluate_transaction(sample_transaction)
    assert result["fraud_score"] == 0.6
    assert result["decision"] == "review"

def test_evaluate_with_engine(sample_transaction):
    engine = MagicMock()
    engine.evaluate.return_value = {"fraud_score": 0.9, "decision": "block", "reason": "engine flagged"}
    svc = FraudIntegrationService(fraud_engine=engine)
    result = svc.evaluate_transaction(sample_transaction)
    # engine result should overwrite defaults
    assert result["fraud_score"] == 0.9
    assert result["decision"] == "block"
    assert result["reason"] == "engine flagged"
    engine.evaluate.assert_called_once()
