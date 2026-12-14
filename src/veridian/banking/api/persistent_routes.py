"""Tenant-authorized HTTP adapter for durable banking operations.

This router is deliberately separate from the legacy in-memory router. Callers
must construct it with an explicitly configured PersistentBankingService.
It is not mounted by the default ASGI application.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, NamedTuple

from fastapi import APIRouter, HTTPException, Request, status

from ...auth import apply_auth_constraints, decode_jwt
from ..account import AccountNotFoundError, InsufficientFundsError
from ..transaction import IdempotencyConflictError, InvalidTransactionError
from .schemas import AccountResponse, TransactionResponse, TransferRequest

if TYPE_CHECKING:
    from ...config import ServiceConfig
    from ..services.persistent_banking_service import PersistentBankingService


class BankingPrincipal(NamedTuple):
    subject: str
    tenant_id: str


def _principal(request: Request, config: ServiceConfig, required_scope: str) -> BankingPrincipal:
    authorization = request.headers.get("Authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Bearer token required")

    context = decode_jwt(authorization.split(" ", 1)[1], config)
    if context is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid bearer token")
    context = apply_auth_constraints(context, config)

    if required_scope not in context.scopes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Required scope is missing")

    endpoint = f"{request.method} {request.url.path}"
    if context.allowed_endpoints is not None and endpoint not in context.allowed_endpoints:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Endpoint is not permitted")

    tenant_id = request.headers.get("X-Tenant-Id", "").strip()
    if not tenant_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="X-Tenant-Id header is required")
    if tenant_id not in context.tenants:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Credential does not permit this tenant")

    return BankingPrincipal(subject=context.subject, tenant_id=tenant_id)


def create_persistent_banking_router(
    config: ServiceConfig,
    service: PersistentBankingService,
) -> APIRouter:
    """Create a router bound to a durable service and strict JWT tenant checks."""
    router = APIRouter(prefix="/v1/persistent-banking", tags=["persistent-banking"])

    @router.get("/accounts/{account_id}", response_model=AccountResponse)
    def get_account(account_id: str, request: Request):
        principal = _principal(request, config, "banking:read")
        try:
            account = service.get_account(principal.tenant_id, account_id)
            if account.customer_id != principal.subject:
                raise AccountNotFoundError("Account not found")
        except AccountNotFoundError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found") from None
        return AccountResponse(
            id=account.id,
            customer_id=account.customer_id,
            account_number=account.account_number,
            type=account.type.value,
            status=account.status.value,
            balance=str(account.balance),
            available_balance=str(account.available_balance),
            currency=account.currency,
            overdraft_limit=str(account.overdraft_limit),
            created_at=account.created_at.isoformat(),
            updated_at=account.updated_at.isoformat(),
        )

    @router.post("/transfers", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
    def transfer(body: TransferRequest, request: Request):
        principal = _principal(request, config, "banking:write")
        if not body.idempotency_key or not body.idempotency_key.strip():
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="idempotency_key is required")
        try:
            amount = Decimal(body.amount)
            transaction = service.transfer(
                tenant_id=principal.tenant_id,
                idempotency_key=body.idempotency_key,
                source_account_id=body.source_account_id,
                dest_account_id=body.dest_account_id,
                amount=amount,
                currency=body.currency,
                description=body.description,
                source_customer_id=principal.subject,
            )
        except (InvalidOperation, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid transfer amount or request") from exc
        except AccountNotFoundError:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found") from None
        except InsufficientFundsError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except InvalidTransactionError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

        return TransactionResponse(
            id=transaction.id,
            idempotency_key=transaction.idempotency_key,
            type=transaction.type.value,
            status=transaction.status.value,
            source_account_id=transaction.source_account_id,
            dest_account_id=transaction.dest_account_id,
            amount=str(transaction.amount),
            currency=transaction.currency,
            description=transaction.description,
            fraud_score=transaction.fraud_score,
            fraud_decision=transaction.fraud_decision,
            created_at=transaction.created_at.isoformat(),
            completed_at=transaction.completed_at.isoformat() if transaction.completed_at else None,
            reference_number=transaction.reference_number or None,
        )

    return router
