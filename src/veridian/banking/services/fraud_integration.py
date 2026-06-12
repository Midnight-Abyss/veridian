"""Fraud integration service connecting Veridian with banking."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..transaction import Transaction


class FraudIntegrationService:
    def __init__(self, fraud_engine=None) -> None:
        self._fraud_engine = fraud_engine
        self._blocked_count = 0
        self._review_count = 0
        self._approved_count = 0

    # Compatibility alias used by existing integration test
    def evaluate(self, transaction):
        """Legacy alias for evaluate_transaction.

        The integration test expects ``evaluate`` to return the decision string
        (e.g., ``'clean'`` or ``'block'``). We delegate to ``evaluate_transaction``
        and map the ``decision`` field to legacy terms.
        """
        result = self.evaluate_transaction(transaction)
        # Map decision to legacy strings
        decision_map = {
            "approve": "clean",
            "review": "review",
            "block": "block",
        }
        decision = result.get("decision") or "approve"
        return decision_map.get(decision, decision)

    def evaluate_transaction(self, transaction: Transaction) -> dict:
        result = {
            "fraud_score": 0.0,
            "decision": "approve",
            "reason": "",
        }

        if transaction.amount >= Decimal("10000.00"):
            result["fraud_score"] = 0.3
            result["reason"] = "high_value_transaction"

        if transaction.amount >= Decimal("50000.00"):
            result["fraud_score"] = 0.6
            result["decision"] = "review"
            result["reason"] = "very_high_value_transaction"

        if self._fraud_engine:
            try:
                engine_result = self._fraud_engine.evaluate(
                    {
                        "transaction_id": transaction.id,
                        "amount": float(transaction.amount),
                        "type": transaction.type.value,
                    }
                )
                result.update(engine_result)
            except Exception:
                pass

        return result

    def apply_fraud_check(self, transaction: Transaction) -> Transaction:
        result = self.evaluate_transaction(transaction)

        transaction.fraud_score = result["fraud_score"]
        transaction.fraud_decision = result["decision"]
        transaction.fraud_reason = result["reason"]

        if result["decision"] == "block":
            transaction.flag_fraud(
                score=result["fraud_score"],
                decision=result["decision"],
                reason=result["reason"],
            )
            self._blocked_count += 1
        elif result["decision"] == "review":
            transaction.mark_for_review()
            self._review_count += 1
        else:
            self._approved_count += 1

        return transaction

    @property
    def stats(self) -> dict:
        return {
            "blocked": self._blocked_count,
            "review": self._review_count,
            "approved": self._approved_count,
            "total": self._blocked_count + self._review_count + self._approved_count,
        }
