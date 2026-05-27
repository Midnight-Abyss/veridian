"""Reconciliation engine for balance verification and integrity checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from ..enums import EntryType


@dataclass
class ReconciliationResult:
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    is_balanced: bool = True
    total_debits: Decimal = Decimal("0.00")
    total_credits: Decimal = Decimal("0.00")
    difference: Decimal = Decimal("0.00")
    account_balances: dict = field(default_factory=dict)
    discrepancies: list = field(default_factory=list)
    ledger_entries_count: int = 0
    transactions_count: int = 0

    def to_dict(self) -> dict:
        """Serialize to a JSON-safe dictionary."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "is_balanced": self.is_balanced,
            "total_debits": str(self.total_debits),
            "total_credits": str(self.total_credits),
            "difference": str(self.difference),
            "account_balances": self.account_balances,
            "discrepancies": self.discrepancies,
            "ledger_entries_count": self.ledger_entries_count,
            "transactions_count": self.transactions_count,
        }


class ReconciliationEngine:
    def __init__(self, ledger_service, account_service, transaction_service) -> None:
        self._ledger_service = ledger_service
        self._account_service = account_service
        self._transaction_service = transaction_service

    def reconcile_all(self) -> ReconciliationResult:
        result = ReconciliationResult()

        result.ledger_entries_count = self._ledger_service.global_chain.total_entries

        total_debits = Decimal("0.00")
        total_credits = Decimal("0.00")

        for entry in self._ledger_service.global_chain.entries:
            if entry.entry_type == EntryType.DEBIT:
                total_debits += entry.amount
            else:
                total_credits += entry.amount

        result.total_debits = total_debits
        result.total_credits = total_credits
        result.difference = total_credits - total_debits

        if result.difference != Decimal("0.00"):
            result.is_balanced = False
            result.discrepancies.append(
                {
                    "type": "global_imbalance",
                    "total_debits": str(total_debits),
                    "total_credits": str(total_credits),
                    "difference": str(result.difference),
                }
            )

        return result

    def reconcile_account(self, account_id: str) -> ReconciliationResult:
        result = ReconciliationResult()

        try:
            account = self._account_service.get_account(account_id)
        except Exception:
            result.is_balanced = False
            result.discrepancies.append(
                {
                    "type": "account_not_found",
                    "account_id": account_id,
                }
            )
            return result

        ledger_balance = self._ledger_service.get_balance(account_id)
        account_balance = account.balance

        result.account_balances[account_id] = {
            "ledger_balance": str(ledger_balance),
            "account_balance": str(account_balance),
            "difference": str(ledger_balance - account_balance),
        }

        if ledger_balance != account_balance:
            result.is_balanced = False
            result.discrepancies.append(
                {
                    "type": "balance_mismatch",
                    "account_id": account_id,
                    "ledger_balance": str(ledger_balance),
                    "account_balance": str(account_balance),
                    "difference": str(ledger_balance - account_balance),
                }
            )

        entries = self._ledger_service.get_entries(account_id)
        result.ledger_entries_count = len(entries)

        for entry in entries:
            if entry.entry_type == EntryType.DEBIT:
                result.total_debits += entry.amount
            else:
                result.total_credits += entry.amount

        result.difference = result.total_credits - result.total_debits

        chain_integrity = self._ledger_service.verify_integrity(account_id)
        if not chain_integrity:
            result.is_balanced = False
            result.discrepancies.append(
                {
                    "type": "chain_integrity_failure",
                    "account_id": account_id,
                }
            )

        return result

    def verify_transaction_integrity(self, transaction_id: str) -> bool:
        return self._ledger_service.verify_double_entry(transaction_id)  # type: ignore[no-any-return]

    def find_orphaned_entries(self) -> list[dict]:
        orphaned = []

        for entry in self._ledger_service.global_chain.entries:
            try:
                self._transaction_service.get_transaction(entry.transaction_id)
            except Exception:
                orphaned.append(
                    {
                        "entry_id": entry.id,
                        "transaction_id": entry.transaction_id,
                        "account_id": entry.account_id,
                        "amount": str(entry.amount),
                    }
                )

        return orphaned

    def generate_daily_report(self, date: datetime | None = None) -> dict:
        check_date = date or datetime.now(timezone.utc)
        day_start = check_date.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = check_date.replace(hour=23, minute=59, second=59, microsecond=999999)

        return {
            "date": check_date.isoformat(),
            "period": {
                "start": day_start.isoformat(),
                "end": day_end.isoformat(),
            },
            "reconciliation": self.reconcile_all().to_dict(),
            "orphaned_entries": self.find_orphaned_entries(),
        }
