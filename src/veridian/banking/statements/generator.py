"""Statement generation for account holders."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from decimal import Decimal


class StatementGenerator:
    def __init__(self, ledger_service, account_service) -> None:
        self._ledger_service = ledger_service
        self._account_service = account_service

    def generate_csv(
        self,
        account_id: str,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
    ) -> str:
        account = self._account_service.get_account(account_id)
        entries = self._ledger_service.get_statement(account_id, from_date, to_date, limit=10000)

        output = io.StringIO()
        writer = csv.writer(output)

        writer.writerow(
            [
                "Date",
                "Description",
                "Reference",
                "Debit",
                "Credit",
                "Balance",
            ]
        )

        running_balance = Decimal("0.00")

        for entry in entries:
            debit = str(entry.amount) if entry.entry_type.value == "debit" else ""
            credit = str(entry.amount) if entry.entry_type.value == "credit" else ""
            running_balance = entry.balance_after

            writer.writerow(
                [
                    entry.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                    entry.description or entry.transaction_id,
                    entry.transaction_id,
                    debit,
                    credit,
                    str(running_balance),
                ]
            )

        writer.writerow([])
        writer.writerow(
            [
                "Account",
                account.account_number,
                "",
                "",
                "",
                f"Closing Balance: {running_balance}",
            ]
        )

        return output.getvalue()

    def generate_summary(
        self,
        account_id: str,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
    ) -> dict:
        account = self._account_service.get_account(account_id)
        entries = self._ledger_service.get_statement(account_id, from_date, to_date, limit=10000)

        total_debits = Decimal("0.00")
        total_credits = Decimal("0.00")
        transaction_count = 0

        for entry in entries:
            if entry.entry_type.value == "debit":
                total_debits += entry.amount
            else:
                total_credits += entry.amount
            transaction_count += 1

        return {
            "account_id": account_id,
            "account_number": account.account_number,
            "account_type": account.type.value,
            "currency": account.currency,
            "opening_balance": str(entries[0].balance_before) if entries else str(account.balance),
            "closing_balance": str(entries[-1].balance_after) if entries else str(account.balance),
            "total_debits": str(total_debits),
            "total_credits": str(total_credits),
            "transaction_count": transaction_count,
            "period": {
                "from": from_date.isoformat() if from_date else None,
                "to": to_date.isoformat() if to_date else None,
            },
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
