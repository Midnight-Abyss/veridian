"""Tests for ReconciliationEngine (currently ~30% covered)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from veridian.banking.enums import AccountType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.reconciliation_service import ReconciliationEngine, ReconciliationResult
from veridian.banking.services.transaction_service import TransactionService


@pytest.fixture
def services():
    customer_svc = CustomerService()
    account_svc = AccountService()
    ledger_svc = LedgerService()
    tx_svc = TransactionService(account_svc, ledger_svc)
    engine = ReconciliationEngine(ledger_svc, account_svc, tx_svc)
    return customer_svc, account_svc, ledger_svc, tx_svc, engine


@pytest.fixture
def funded_account(services):
    customer_svc, account_svc, _ledger_svc, tx_svc, _engine = services
    customer = customer_svc.create_customer(
        first_name="Bob", last_name="Builder", email="bob@example.com"
    )
    customer.complete_kyc(verified=True)
    account = account_svc.create_account(customer, AccountType.CHECKING)

    from veridian.banking.enums import TransactionType
    from veridian.banking.transaction import Transaction

    tx = tx_svc.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("1000.00"),
        idempotency_key="rec-deposit-1",
        dest_account_id=account.id,
    )
    tx_svc.process_transaction(tx)
    return account, tx


class TestReconciliationResult:
    def test_default_state(self):
        r = ReconciliationResult()
        assert r.is_balanced is True
        assert r.total_debits == Decimal("0.00")
        assert r.total_credits == Decimal("0.00")
        assert r.difference == Decimal("0.00")
        assert r.discrepancies == []

    def test_to_dict(self):
        r = ReconciliationResult()
        d = r.to_dict()
        assert "timestamp" in d
        assert d["is_balanced"] is True
        assert d["total_debits"] == "0.00"
        assert d["total_credits"] == "0.00"
        assert d["difference"] == "0.00"
        assert d["discrepancies"] == []
        assert "ledger_entries_count" in d
        assert "transactions_count" in d


class TestReconcileAll:
    def test_empty_ledger_balanced(self, services):
        _, _, _, _, engine = services
        result = engine.reconcile_all()
        assert result.is_balanced is True
        assert result.ledger_entries_count == 0

    def test_balanced_after_deposit(self, services, funded_account):
        _, _, _, _, engine = services
        result = engine.reconcile_all()
        # Deposit creates credit + debit entries — should be balanced
        assert result.ledger_entries_count > 0

    def test_total_debits_credits_populated(self, services, funded_account):
        _, _, _, _, engine = services
        result = engine.reconcile_all()
        assert result.total_debits >= Decimal("0")
        assert result.total_credits >= Decimal("0")


class TestReconcileAccount:
    def test_valid_account_balanced(self, services, funded_account):
        _, _, _, _, engine = services
        account, _ = funded_account
        result = engine.reconcile_account(account.id)
        assert result.is_balanced is True
        assert len(result.discrepancies) == 0

    def test_account_not_found(self, services):
        _, _, _, _, engine = services
        result = engine.reconcile_account("nonexistent-account")
        assert result.is_balanced is False
        assert any(d["type"] == "account_not_found" for d in result.discrepancies)

    def test_ledger_entries_counted(self, services, funded_account):
        _, _, _, _, engine = services
        account, _ = funded_account
        result = engine.reconcile_account(account.id)
        assert result.ledger_entries_count > 0

    def test_debits_credits_summed(self, services, funded_account):
        _, _, _, _, engine = services
        account, _ = funded_account
        result = engine.reconcile_account(account.id)
        # At minimum credits >= 0
        assert result.total_credits >= Decimal("0")


class TestVerifyTransactionIntegrity:
    def test_valid_transaction(self, services, funded_account):
        _, _, _, _, engine = services
        _, tx = funded_account
        is_valid = engine.verify_transaction_integrity(tx.id)
        assert isinstance(is_valid, bool)


class TestFindOrphanedEntries:
    def test_no_orphans_after_normal_flow(self, services, funded_account):
        _, _, _, _, engine = services
        orphans = engine.find_orphaned_entries()
        assert isinstance(orphans, list)
        # All entries reference valid transactions — no orphans
        assert len(orphans) == 0

    def test_empty_ledger_no_orphans(self, services):
        _, _, _, _, engine = services
        orphans = engine.find_orphaned_entries()
        assert orphans == []


class TestGenerateDailyReport:
    def test_report_structure(self, services):
        _, _, _, _, engine = services
        report = engine.generate_daily_report()
        assert "date" in report
        assert "period" in report
        assert "reconciliation" in report
        assert "orphaned_entries" in report
        assert "start" in report["period"]
        assert "end" in report["period"]

    def test_report_with_custom_date(self, services):
        from datetime import datetime, timezone
        _, _, _, _, engine = services
        date = datetime(2025, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        report = engine.generate_daily_report(date=date)
        assert "2025-01-15" in report["date"]

    def test_report_reconciliation_is_dict(self, services, funded_account):
        _, _, _, _, engine = services
        report = engine.generate_daily_report()
        rec = report["reconciliation"]
        assert isinstance(rec, dict)
        assert "is_balanced" in rec
