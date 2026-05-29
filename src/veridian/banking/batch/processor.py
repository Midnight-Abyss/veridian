"""Batch processing for end-of-day banking operations."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal


@dataclass
class BatchJob:
    id: str
    job_type: str
    status: str = "pending"
    started_at: datetime | None = None
    completed_at: datetime | None = None
    items_processed: int = 0
    items_total: int = 0
    errors: list = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


class BatchProcessor:
    def __init__(self, account_service, transaction_service, ledger_service, reconciliation_service) -> None:
        self._account_service = account_service
        self._transaction_service = transaction_service
        self._ledger_service = ledger_service
        self._reconciliation_service = reconciliation_service
        self._jobs: dict[str, BatchJob] = []  # type: ignore[assignment]

    def run_end_of_day(self, date: datetime | None = None) -> BatchJob:
        job = BatchJob(
            id=str(uuid.uuid4()),
            job_type="end_of_day",
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        self._jobs.append(job)  # type: ignore[attr-defined]

        try:
            self._reset_daily_limits(job)
            self._apply_interest(job)
            self._run_reconciliation(job)
            self._generate_statements(job)

            job.status = "completed"
            job.completed_at = datetime.now(timezone.utc)
        except Exception as e:
            job.status = "failed"
            job.errors.append(str(e))
            job.completed_at = datetime.now(timezone.utc)

        return job

    def run_reconciliation_batch(self) -> BatchJob:
        job = BatchJob(
            id=str(uuid.uuid4()),
            job_type="reconciliation",
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        self._jobs.append(job)  # type: ignore[attr-defined]

        try:
            result = self._reconciliation_service.reconcile_all()
            job.items_processed = result.ledger_entries_count
            job.metadata["is_balanced"] = result.is_balanced
            job.metadata["difference"] = str(result.difference)

            if not result.is_balanced:
                job.errors.extend([str(d) for d in result.discrepancies])

            job.status = "completed" if result.is_balanced else "completed_with_warnings"
            job.completed_at = datetime.now(timezone.utc)
        except Exception as e:
            job.status = "failed"
            job.errors.append(str(e))
            job.completed_at = datetime.now(timezone.utc)

        return job

    def _reset_daily_limits(self, job: BatchJob) -> None:
        accounts = self._account_service._accounts.values()
        job.items_total = len(accounts)

        for account in accounts:
            try:
                account.reset_daily_limit()
                job.items_processed += 1
            except Exception as e:
                job.errors.append(f"Failed to reset limits for {account.id}: {e}")

    def _apply_interest(self, job: BatchJob) -> None:
        accounts = [a for a in self._account_service._accounts.values() if a.interest_rate > Decimal("0.00")]

        for account in accounts:
            try:
                interest = account.apply_interest()
                if interest > Decimal("0.00"):
                    job.items_processed += 1
            except Exception as e:
                job.errors.append(f"Failed to apply interest for {account.id}: {e}")

    def _run_reconciliation(self, job: BatchJob) -> None:
        result = self._reconciliation_service.reconcile_all()
        job.metadata["reconciliation"] = {
            "is_balanced": result.is_balanced,
            "total_debits": str(result.total_debits),
            "total_credits": str(result.total_credits),
            "difference": str(result.difference),
        }

    def _generate_statements(self, job: BatchJob) -> None:
        job.metadata["statements_generated"] = 0

    def get_job(self, job_id: str) -> BatchJob | None:
        for job in self._jobs:
            if job.id == job_id:  # type: ignore[attr-defined]
                return job  # type: ignore[return-value]
        return None

    def list_jobs(self, limit: int = 50) -> list[BatchJob]:
        return self._jobs[-limit:]  # type: ignore[index,return-value]

    @property
    def total_jobs(self) -> int:
        return len(self._jobs)
