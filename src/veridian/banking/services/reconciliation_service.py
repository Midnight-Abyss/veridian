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
    currency_totals: dict = field(default_factory=dict)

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
            "currency_totals": self.currency_totals,
        }


class ReconciliationEngine:
    def __init__(self, ledger_service, account_service, transaction_service) -> None:
        self._ledger_service = ledger_service
        self._account_service = account_service
        self._transaction_service = transaction_service

    @staticmethod
    def _balance_from_entries(entries, account_id: str) -> Decimal:
        balance = Decimal("0.00")
        for entry in entries:
            if entry.account_id != account_id:
                continue
            if entry.entry_type == EntryType.CREDIT:
                balance += entry.amount
            elif entry.entry_type == EntryType.DEBIT:
                balance -= entry.amount
        return balance

    def reconcile_all(self) -> ReconciliationResult:
        """Reconcile account balances and chain integrity without netting currencies.

        Account-level ledger entries are not a complete general ledger: deposits,
        withdrawals, fees and interest may have a single account-side posting.
        Therefore aggregate debit/credit equality is not a valid global invariant.
        """
        result = ReconciliationResult()
        snapshot = self._ledger_service.get_consistent_snapshot()
        entries = snapshot["global_entries"]
        result.ledger_entries_count = len(entries)

        currency_totals: dict[str, dict[str, Decimal]] = {}
        account_ids = {entry.account_id for entry in entries}
        for entry in entries:
            totals = currency_totals.setdefault(
                entry.currency,
                {"debits": Decimal("0.00"), "credits": Decimal("0.00")},
            )
            if entry.entry_type == EntryType.DEBIT:
                totals["debits"] += entry.amount
                result.total_debits += entry.amount
            elif entry.entry_type == EntryType.CREDIT:
                totals["credits"] += entry.amount
                result.total_credits += entry.amount
            else:
                result.is_balanced = False
                result.discrepancies.append(
                    {"type": "invalid_entry_type", "entry_id": entry.id}
                )

        result.currency_totals = {
            currency: {key: str(value) for key, value in totals.items()}
            for currency, totals in sorted(currency_totals.items())
        }

        if not snapshot["global_integrity"]:
            result.is_balanced = False
            result.discrepancies.append({"type": "global_chain_integrity_failure"})

        for account_id in sorted(account_ids):
            try:
                account = self._account_service.get_account(account_id)
            except Exception:
                result.is_balanced = False
                result.discrepancies.append(
                    {"type": "ledger_account_not_found", "account_id": account_id}
                )
                continue

            account_entries = snapshot["account_entries"].get(account_id, ())
            global_account_entries = [
                entry for entry in entries if entry.account_id == account_id
            ]
            invalid_currency_entries = [
                entry.id for entry in global_account_entries
                if entry.currency != account.currency
            ]
            if invalid_currency_entries:
                result.is_balanced = False
                result.discrepancies.append(
                    {
                        "type": "account_currency_mismatch",
                        "account_id": account_id,
                        "entry_ids": invalid_currency_entries,
                    }
                )

            if not snapshot["account_integrity"].get(account_id, True):
                result.is_balanced = False
                result.discrepancies.append(
                    {"type": "account_chain_integrity_failure", "account_id": account_id}
                )

            ledger_balance = self._balance_from_entries(account_entries, account_id)
            difference = ledger_balance - account.balance
            result.account_balances[account_id] = {
                "currency": account.currency,
                "ledger_balance": str(ledger_balance),
                "account_balance": str(account.balance),
                "difference": str(difference),
            }
            if difference != Decimal("0.00"):
                result.is_balanced = False
                result.discrepancies.append(
                    {
                        "type": "balance_mismatch",
                        "account_id": account_id,
                        "ledger_balance": str(ledger_balance),
                        "account_balance": str(account.balance),
                        "difference": str(difference),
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

        snapshot = self._ledger_service.get_consistent_snapshot()
        entries = snapshot["account_entries"].get(account_id, ())
        ledger_balance = self._balance_from_entries(entries, account_id)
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

        result.ledger_entries_count = len(entries)

        for entry in entries:
            if entry.entry_type == EntryType.DEBIT:
                result.total_debits += entry.amount
            else:
                result.total_credits += entry.amount

        result.difference = result.total_credits - result.total_debits

        chain_integrity = snapshot["account_integrity"].get(account_id, False)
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

        for entry in self._ledger_service.get_consistent_snapshot()["global_entries"]:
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
