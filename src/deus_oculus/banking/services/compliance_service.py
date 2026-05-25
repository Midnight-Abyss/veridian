"""Compliance service for KYC/AML, sanctions screening, and transaction monitoring."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from ..customer import Customer, RiskRating
from ..enums import TransactionType

if TYPE_CHECKING:
    from ..transaction import Transaction


class ComplianceAlert:
    def __init__(
        self,
        alert_type: str,
        severity: str,
        description: str,
        entity_id: str,
        entity_type: str,
        metadata: dict | None = None,
    ) -> None:
        self.id = hashlib.sha256(f"{alert_type}{entity_id}{datetime.now(timezone.utc).isoformat()}".encode()).hexdigest()[:16]
        self.alert_type = alert_type
        self.severity = severity
        self.description = description
        self.entity_id = entity_id
        self.entity_type = entity_type
        self.metadata = metadata or {}
        self.created_at = datetime.now(timezone.utc)
        self.status = "open"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "alert_type": self.alert_type,
            "severity": self.severity,
            "description": self.description,
            "entity_id": self.entity_id,
            "entity_type": self.entity_type,
            "metadata": self.metadata,
            "created_at": self.created_at.isoformat(),
            "status": self.status,
        }


class ComplianceService:
    CTR_THRESHOLD = Decimal("10000.00")
    SAR_THRESHOLD = Decimal("5000.00")
    RAPID_TRANSFER_WINDOW_SECONDS = 300
    RAPID_TRANSFER_COUNT = 5

    def __init__(self) -> None:
        self._alerts: list[ComplianceAlert] = []
        self._transaction_history: list[dict] = []

    def screen_customer(self, customer: Customer) -> list[ComplianceAlert]:
        alerts = []

        if not customer.is_kyc_verified():
            alerts.append(
                ComplianceAlert(
                    alert_type="kyc_not_verified",
                    severity="high",
                    description=f"Customer {customer.id} has not completed KYC verification",
                    entity_id=customer.id,
                    entity_type="customer",
                )
            )

        if customer.requires_enhanced_due_diligence():
            alerts.append(
                ComplianceAlert(
                    alert_type="edd_required",
                    severity="critical",
                    description=f"Customer {customer.id} requires enhanced due diligence",
                    entity_id=customer.id,
                    entity_type="customer",
                    metadata={
                        "pep_status": customer.pep_status,
                        "risk_rating": customer.risk_rating.value,
                    },
                )
            )

        if customer.sanctions_match:
            alerts.append(
                ComplianceAlert(
                    alert_type="sanctions_match",
                    severity="critical",
                    description=f"Customer {customer.id} matched sanctions list",
                    entity_id=customer.id,
                    entity_type="customer",
                )
            )

        self._alerts.extend(alerts)
        return alerts

    def screen_transaction(self, transaction: Transaction, customer: Customer | None = None) -> list[ComplianceAlert]:
        alerts = []

        if transaction.amount >= self.CTR_THRESHOLD:
            alerts.append(
                ComplianceAlert(
                    alert_type="ctr_required",
                    severity="medium",
                    description=f"Transaction {transaction.id} exceeds CTR threshold ({transaction.amount} >= {self.CTR_THRESHOLD})",
                    entity_id=transaction.id,
                    entity_type="transaction",
                    metadata={
                        "amount": str(transaction.amount),
                        "threshold": str(self.CTR_THRESHOLD),
                    },
                )
            )

        if transaction.type in (TransactionType.WIRE_OUT, TransactionType.WIRE_IN) and transaction.amount >= self.SAR_THRESHOLD:
            alerts.append(
                ComplianceAlert(
                    alert_type="wire_monitoring",
                    severity="medium",
                    description=f"Wire transaction {transaction.id} requires monitoring",
                    entity_id=transaction.id,
                    entity_type="transaction",
                    metadata={
                        "amount": str(transaction.amount),
                        "type": transaction.type.value,
                    },
                )
            )

        if customer and customer.risk_rating in (RiskRating.HIGH, RiskRating.CRITICAL) and transaction.amount >= Decimal("1000.00"):
            alerts.append(
                ComplianceAlert(
                    alert_type="high_risk_transaction",
                    severity="high",
                    description=f"High-risk customer {customer.id} initiated transaction {transaction.id}",
                    entity_id=transaction.id,
                    entity_type="transaction",
                    metadata={
                        "customer_risk": customer.risk_rating.value,
                        "amount": str(transaction.amount),
                    },
                )
            )

        self._check_structuring(transaction, customer)
        self._check_rapid_transfers(transaction)

        self._alerts.extend(alerts)
        return alerts

    def _check_structuring(self, transaction: Transaction, customer: Customer | None) -> None:
        if not customer:
            return

        recent = [
            t
            for t in self._transaction_history
            if t.get("customer_id") == customer.id and t.get("amount", Decimal("0")) < self.CTR_THRESHOLD
        ]

        total = sum(Decimal(str(t.get("amount", 0))) for t in recent)

        if total >= self.CTR_THRESHOLD and len(recent) >= 3:
            alert = ComplianceAlert(
                alert_type="potential_structuring",
                severity="critical",
                description=f"Potential structuring detected for customer {customer.id}: {len(recent)} transactions totaling {total}",
                entity_id=customer.id,
                entity_type="customer",
                metadata={
                    "transaction_count": len(recent),
                    "total_amount": str(total),
                },
            )
            self._alerts.append(alert)

    def _check_rapid_transfers(self, transaction: Transaction) -> None:
        self._transaction_history.append(
            {
                "transaction_id": transaction.id,
                "source_account_id": transaction.source_account_id,
                "dest_account_id": transaction.dest_account_id,
                "amount": str(transaction.amount),
                "timestamp": transaction.created_at.isoformat(),
                "customer_id": transaction.metadata.get("customer_id"),
            }
        )

    def get_alerts(
        self,
        entity_id: str | None = None,
        alert_type: str | None = None,
        severity: str | None = None,
        status: str | None = None,
    ) -> list[ComplianceAlert]:
        alerts = self._alerts

        if entity_id:
            alerts = [a for a in alerts if a.entity_id == entity_id]
        if alert_type:
            alerts = [a for a in alerts if a.alert_type == alert_type]
        if severity:
            alerts = [a for a in alerts if a.severity == severity]
        if status:
            alerts = [a for a in alerts if a.status == status]

        return alerts

    def resolve_alert(self, alert_id: str, notes: str = "") -> ComplianceAlert | None:
        for alert in self._alerts:
            if alert.id == alert_id:
                alert.status = "resolved"
                alert.metadata["resolved_at"] = datetime.now(timezone.utc).isoformat()
                if notes:
                    alert.metadata["resolution_notes"] = notes
                return alert
        return None

    @property
    def total_alerts(self) -> int:
        return len(self._alerts)

    @property
    def open_alerts(self) -> int:
        return sum(1 for a in self._alerts if a.status == "open")

    @property
    def critical_alerts(self) -> int:
        return sum(1 for a in self._alerts if a.severity == "critical")
