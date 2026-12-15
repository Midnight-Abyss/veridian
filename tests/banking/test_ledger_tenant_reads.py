"""Regression tests for tenant-scoped in-memory ledger reads."""

from decimal import Decimal

import pytest

from veridian.banking.enums import EntryType
from veridian.banking.services.ledger_service import LedgerService


def _entry(service, transaction_id, tenant_id, amount):
    return service.create_entry(
        transaction_id=transaction_id,
        account_id="shared-account-id",
        entry_type=EntryType.CREDIT,
        amount=Decimal(amount),
        currency="USD",
        balance_before=Decimal("0.00"),
        balance_after=Decimal(amount),
        tenant_id=tenant_id,
    )


def test_ledger_reads_and_balance_are_scoped_to_tenant():
    service = LedgerService()
    entry_a = _entry(service, "shared-transaction", "tenant-a", "10.00")
    entry_b = _entry(service, "shared-transaction", "tenant-b", "99.00")

    assert service.get_entries_for_tenant("shared-account-id", "tenant-a") == [entry_a]
    assert service.get_entries_for_tenant("shared-account-id", "tenant-b") == [entry_b]
    assert service.get_transaction_entries_for_tenant("shared-transaction", "tenant-a") == [entry_a]
    assert service.get_transaction_entries_for_tenant("shared-transaction", "tenant-b") == [entry_b]
    assert service.get_balance_for_tenant("shared-account-id", "tenant-a") == Decimal("10.00")
    assert service.get_balance_for_tenant("shared-account-id", "tenant-b") == Decimal("99.00")


@pytest.mark.parametrize("tenant_id", ["", "   ", None])
def test_ledger_tenant_reads_reject_missing_tenant(tenant_id):
    service = LedgerService()
    with pytest.raises(ValueError, match="tenant_id"):
        service.get_entries_for_tenant("account", tenant_id)


@pytest.mark.parametrize("limit", [0, -1, 501, True, 1.5])
def test_tenant_statement_limit_is_bounded(limit):
    service = LedgerService()
    with pytest.raises(ValueError, match="between 1 and 500"):
        service.get_statement_for_tenant("account", "tenant-a", limit=limit)
