"""Banking API routes."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from ..account import AccountError, AccountFrozenError, AccountClosedError, InsufficientFundsError, InvalidAccountOperationError, AccountNotFoundError
from ..customer import Customer, KYCStatus, RiskRating, Address, CustomerError, KYCValidationError
from ..enums import AccountType
from .schemas import (
    AccountResponse,
    BalanceResponse,
    ComplianceAlertResponse,
    CreateAccountRequest,
    CreateCustomerRequest,
    CreateTransactionRequest,
    CustomerResponse,
    DepositRequest,
    ErrorResponse,
    LedgerEntryResponse,
    TransactionResponse,
    TransferRequest,
    WireTransferRequest,
    WithdrawalRequest,
)

router = APIRouter(prefix="/v1/banking", tags=["banking"])

_services: dict = {}


def init_services(services: dict) -> None:
    global _services
    _services = services


def _get_service(name: str):
    if name not in _services:
        raise HTTPException(status_code=500, detail=f"Service {name} not initialized")
    return _services[name]


def _handle_error(e: Exception, status_code: int = 400) -> None:
    raise HTTPException(status_code=status_code, detail=str(e))


@router.post("/customers", response_model=CustomerResponse, status_code=201)
def create_customer(req: CreateCustomerRequest):
    customer_service = _get_service("customer_service")
    try:
        customer = customer_service.create_customer(
            first_name=req.first_name,
            last_name=req.last_name,
            email=req.email,
            phone=req.phone,
            date_of_birth=req.date_of_birth,
            nationality=req.nationality,
            external_id=req.external_id,
            address=Address.from_dict(req.address) if req.address else Address(),
        )
    except CustomerError as e:
        _handle_error(e)

    return CustomerResponse(
        id=customer.id,
        external_id=customer.external_id,
        first_name=customer.first_name,
        last_name=customer.last_name,
        email=customer.email,
        phone=customer.phone,
        kyc_status=customer.kyc_status.value,
        risk_rating=customer.risk_rating.value,
        risk_score=customer.risk_score,
        sanctions_screened=customer.sanctions_screened,
        sanctions_match=customer.sanctions_match,
        created_at=customer.created_at.isoformat(),
    )


@router.get("/customers/{customer_id}", response_model=CustomerResponse)
def get_customer(customer_id: str):
    customer_service = _get_service("customer_service")
    try:
        customer = customer_service.get_customer(customer_id)
    except CustomerError as e:
        _handle_error(e, 404)

    return CustomerResponse(
        id=customer.id,
        external_id=customer.external_id,
        first_name=customer.first_name,
        last_name=customer.last_name,
        email=customer.email,
        phone=customer.phone,
        kyc_status=customer.kyc_status.value,
        risk_rating=customer.risk_rating.value,
        risk_score=customer.risk_score,
        sanctions_screened=customer.sanctions_screened,
        sanctions_match=customer.sanctions_match,
        created_at=customer.created_at.isoformat(),
    )


@router.post("/customers/{customer_id}/kyc/verify", response_model=CustomerResponse)
def verify_kyc(customer_id: str):
    customer_service = _get_service("customer_service")
    try:
        customer = customer_service.get_customer(customer_id)
        customer.complete_kyc(verified=True)
    except CustomerError as e:
        _handle_error(e, 404)

    return CustomerResponse(
        id=customer.id,
        external_id=customer.external_id,
        first_name=customer.first_name,
        last_name=customer.last_name,
        email=customer.email,
        phone=customer.phone,
        kyc_status=customer.kyc_status.value,
        risk_rating=customer.risk_rating.value,
        risk_score=customer.risk_score,
        sanctions_screened=customer.sanctions_screened,
        sanctions_match=customer.sanctions_match,
        created_at=customer.created_at.isoformat(),
    )


@router.post("/customers/{customer_id}/sanctions/screen", response_model=CustomerResponse)
def screen_sanctions(customer_id: str, match_found: bool = Query(default=False)):
    customer_service = _get_service("customer_service")
    try:
        customer = customer_service.get_customer(customer_id)
        customer.screen_sanctions(match_found=match_found)
    except CustomerError as e:
        _handle_error(e, 404)

    return CustomerResponse(
        id=customer.id,
        external_id=customer.external_id,
        first_name=customer.first_name,
        last_name=customer.last_name,
        email=customer.email,
        phone=customer.phone,
        kyc_status=customer.kyc_status.value,
        risk_rating=customer.risk_rating.value,
        risk_score=customer.risk_score,
        sanctions_screened=customer.sanctions_screened,
        sanctions_match=customer.sanctions_match,
        created_at=customer.created_at.isoformat(),
    )


@router.post("/accounts", response_model=AccountResponse, status_code=201)
def create_account(req: CreateAccountRequest):
    customer_service = _get_service("customer_service")
    account_service = _get_service("account_service")

    try:
        customer = customer_service.get_customer(req.customer_id)
    except CustomerError as e:
        _handle_error(e, 404)

    try:
        account_type = AccountType(req.account_type)
    except ValueError:
        _handle_error(ValueError(f"Invalid account type: {req.account_type}"))

    try:
        account = account_service.create_account(
            customer=customer,
            account_type=account_type,
            currency=req.currency,
            overdraft_limit=Decimal(req.overdraft_limit),
            interest_rate=Decimal(req.interest_rate),
            daily_withdrawal_limit=Decimal(req.daily_withdrawal_limit),
        )
    except AccountError as e:
        _handle_error(e)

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


@router.get("/accounts/{account_id}", response_model=AccountResponse)
def get_account(account_id: str):
    account_service = _get_service("account_service")
    try:
        account = account_service.get_account(account_id)
    except AccountNotFoundError as e:
        _handle_error(e, 404)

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


@router.get("/accounts/{account_id}/balance", response_model=BalanceResponse)
def get_balance(account_id: str):
    account_service = _get_service("account_service")
    try:
        account = account_service.get_account(account_id)
    except AccountNotFoundError as e:
        _handle_error(e, 404)

    return BalanceResponse(
        account_id=account.id,
        balance=str(account.balance),
        available_balance=str(account.available_balance),
        currency=account.currency,
    )


@router.post("/accounts/{account_id}/freeze", response_model=AccountResponse)
def freeze_account(account_id: str, reason: str = Query(default="")):
    account_service = _get_service("account_service")
    try:
        account = account_service.freeze_account(account_id, reason)
    except AccountError as e:
        _handle_error(e, 404)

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


@router.post("/accounts/{account_id}/unfreeze", response_model=AccountResponse)
def unfreeze_account(account_id: str):
    account_service = _get_service("account_service")
    try:
        account = account_service.unfreeze_account(account_id)
    except AccountError as e:
        _handle_error(e, 404)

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


@router.post("/accounts/{account_id}/close", response_model=AccountResponse)
def close_account(account_id: str):
    account_service = _get_service("account_service")
    try:
        account = account_service.close_account(account_id)
    except AccountError as e:
        _handle_error(e, 404)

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


@router.get("/customers/{customer_id}/accounts", response_model=list[AccountResponse])
def list_customer_accounts(customer_id: str):
    account_service = _get_service("account_service")
    try:
        accounts = account_service.list_accounts(customer_id)
    except AccountError as e:
        _handle_error(e, 404)

    return [
        AccountResponse(
            id=a.id,
            customer_id=a.customer_id,
            account_number=a.account_number,
            type=a.type.value,
            status=a.status.value,
            balance=str(a.balance),
            available_balance=str(a.available_balance),
            currency=a.currency,
            overdraft_limit=str(a.overdraft_limit),
            created_at=a.created_at.isoformat(),
            updated_at=a.updated_at.isoformat(),
        )
        for a in accounts
    ]


@router.post("/transfers", response_model=TransactionResponse, status_code=201)
def transfer(req: TransferRequest):
    payment_service = _get_service("payment_service")
    fraud_service = _get_service("fraud_service")
    compliance_service = _get_service("compliance_service")
    customer_service = _get_service("customer_service")

    try:
        transaction = payment_service.transfer(
            source_account_id=req.source_account_id,
            dest_account_id=req.dest_account_id,
            amount=Decimal(req.amount),
            currency=req.currency,
            description=req.description,
            idempotency_key=req.idempotency_key,
        )
    except AccountError as e:
        _handle_error(e, 404)
    except (InvalidAccountOperationError, InsufficientFundsError) as e:
        _handle_error(e, 422)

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


@router.post("/deposits", response_model=TransactionResponse, status_code=201)
def deposit(req: DepositRequest):
    payment_service = _get_service("payment_service")

    try:
        transaction = payment_service.deposit(
            dest_account_id=req.account_id,
            amount=Decimal(req.amount),
            currency=req.currency,
            description=req.description,
            idempotency_key=req.idempotency_key,
        )
    except AccountError as e:
        _handle_error(e, 404)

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


@router.post("/withdrawals", response_model=TransactionResponse, status_code=201)
def withdraw(req: WithdrawalRequest):
    payment_service = _get_service("payment_service")

    try:
        transaction = payment_service.withdraw(
            source_account_id=req.account_id,
            amount=Decimal(req.amount),
            currency=req.currency,
            description=req.description,
            idempotency_key=req.idempotency_key,
        )
    except AccountError as e:
        _handle_error(e, 404)
    except (InvalidAccountOperationError, InsufficientFundsError) as e:
        _handle_error(e, 422)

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


@router.post("/wires", response_model=TransactionResponse, status_code=201)
def wire_transfer(req: WireTransferRequest):
    payment_service = _get_service("payment_service")

    try:
        transaction = payment_service.wire_transfer(
            source_account_id=req.source_account_id,
            dest_account_id=req.dest_account_id,
            amount=Decimal(req.amount),
            currency=req.currency,
            description=req.description,
            idempotency_key=req.idempotency_key,
            fee=Decimal(req.fee),
        )
    except AccountError as e:
        _handle_error(e, 404)
    except (InvalidAccountOperationError, InsufficientFundsError) as e:
        _handle_error(e, 422)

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


@router.get("/transactions/{transaction_id}", response_model=TransactionResponse)
def get_transaction(transaction_id: str):
    transaction_service = _get_service("transaction_service")
    try:
        transaction = transaction_service.get_transaction(transaction_id)
    except Exception as e:
        _handle_error(e, 404)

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


@router.get("/accounts/{account_id}/transactions", response_model=list[TransactionResponse])
def list_account_transactions(account_id: str, limit: int = Query(default=50, le=100)):
    transaction_service = _get_service("transaction_service")
    try:
        transactions = transaction_service.list_transactions(account_id, limit)
    except Exception as e:
        _handle_error(e, 404)

    return [
        TransactionResponse(
            id=t.id,
            idempotency_key=t.idempotency_key,
            type=t.type.value,
            status=t.status.value,
            source_account_id=t.source_account_id,
            dest_account_id=t.dest_account_id,
            amount=str(t.amount),
            currency=t.currency,
            description=t.description,
            fraud_score=t.fraud_score,
            fraud_decision=t.fraud_decision,
            created_at=t.created_at.isoformat(),
            completed_at=t.completed_at.isoformat() if t.completed_at else None,
            reference_number=t.reference_number or None,
        )
        for t in transactions
    ]


@router.get("/accounts/{account_id}/ledger", response_model=list[LedgerEntryResponse])
def get_ledger(account_id: str, limit: int = Query(default=100, le=500)):
    ledger_service = _get_service("ledger_service")
    try:
        entries = ledger_service.get_statement(account_id, limit=limit)
    except Exception as e:
        _handle_error(e, 404)

    return [
        LedgerEntryResponse(
            id=e.id,
            transaction_id=e.transaction_id,
            account_id=e.account_id,
            entry_type=e.entry_type.value,
            amount=str(e.amount),
            currency=e.currency,
            balance_before=str(e.balance_before),
            balance_after=str(e.balance_after),
            timestamp=e.timestamp.isoformat(),
            hash=e.hash,
        )
        for e in entries
    ]


@router.get("/compliance/alerts", response_model=list[ComplianceAlertResponse])
def get_compliance_alerts(
    entity_id: Optional[str] = None,
    alert_type: Optional[str] = None,
    severity: Optional[str] = None,
    status: Optional[str] = None,
):
    compliance_service = _get_service("compliance_service")
    alerts = compliance_service.get_alerts(
        entity_id=entity_id,
        alert_type=alert_type,
        severity=severity,
        status=status,
    )

    return [
        ComplianceAlertResponse(
            id=a.id,
            alert_type=a.alert_type,
            severity=a.severity,
            description=a.description,
            entity_id=a.entity_id,
            entity_type=a.entity_type,
            status=a.status,
            created_at=a.created_at.isoformat(),
        )
        for a in alerts
    ]


@router.post("/compliance/alerts/{alert_id}/resolve", response_model=ComplianceAlertResponse)
def resolve_alert(alert_id: str, notes: str = Query(default="")):
    compliance_service = _get_service("compliance_service")
    alert = compliance_service.resolve_alert(alert_id, notes)
    if not alert:
        _handle_error(ValueError(f"Alert {alert_id} not found"), 404)

    return ComplianceAlertResponse(
        id=alert.id,
        alert_type=alert.alert_type,
        severity=alert.severity,
        description=alert.description,
        entity_id=alert.entity_id,
        entity_type=alert.entity_type,
        status=alert.status,
        created_at=alert.created_at.isoformat(),
    )


@router.get("/health")
def banking_health():
    return {
        "status": "healthy",
        "service": "deus-oculus-banking",
    }


@router.post("/reconciliation/run")
def run_reconciliation(account_id: Optional[str] = None):
    reconciliation_service = _get_service("reconciliation_service")

    if account_id:
        result = reconciliation_service.reconcile_account(account_id)
    else:
        result = reconciliation_service.reconcile_all()

    return {
        "is_balanced": result.is_balanced,
        "total_debits": str(result.total_debits),
        "total_credits": str(result.total_credits),
        "difference": str(result.difference),
        "ledger_entries_count": result.ledger_entries_count,
        "discrepancies": result.discrepancies,
        "timestamp": result.timestamp.isoformat(),
    }


@router.get("/reconciliation/orphaned")
def find_orphaned_entries():
    reconciliation_service = _get_service("reconciliation_service")
    return reconciliation_service.find_orphaned_entries()


@router.post("/batch/end-of-day")
def run_end_of_day():
    batch_processor = _get_service("batch_processor")
    job = batch_processor.run_end_of_day()

    return {
        "job_id": job.id,
        "job_type": job.job_type,
        "status": job.status,
        "items_processed": job.items_processed,
        "items_total": job.items_total,
        "errors": job.errors,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }


@router.post("/batch/reconciliation")
def run_reconciliation_batch():
    batch_processor = _get_service("batch_processor")
    job = batch_processor.run_reconciliation_batch()

    return {
        "job_id": job.id,
        "job_type": job.job_type,
        "status": job.status,
        "items_processed": job.items_processed,
        "errors": job.errors,
        "metadata": job.metadata,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }


@router.get("/batch/jobs")
def list_batch_jobs(limit: int = Query(default=50, le=100)):
    batch_processor = _get_service("batch_processor")
    jobs = batch_processor.list_jobs(limit)

    return [
        {
            "id": job.id,
            "job_type": job.job_type,
            "status": job.status,
            "items_processed": job.items_processed,
            "items_total": job.items_total,
            "errors": len(job.errors),
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        }
        for job in jobs
    ]


@router.get("/accounts/{account_id}/statement/csv")
def generate_statement_csv(
    account_id: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
):
    from datetime import datetime as dt

    statement_service = _get_service("statement_generator")

    from_dt = dt.fromisoformat(from_date) if from_date else None
    to_dt = dt.fromisoformat(to_date) if to_date else None

    csv_content = statement_service.generate_csv(account_id, from_dt, to_dt)

    return {
        "content_type": "text/csv",
        "data": csv_content,
    }


@router.get("/accounts/{account_id}/statement/summary")
def generate_statement_summary(
    account_id: str,
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
):
    from datetime import datetime as dt

    statement_service = _get_service("statement_generator")

    from_dt = dt.fromisoformat(from_date) if from_date else None
    to_dt = dt.fromisoformat(to_date) if to_date else None

    return statement_service.generate_summary(account_id, from_dt, to_dt)


@router.post("/disputes", status_code=201)
def create_dispute(
    transaction_id: str,
    customer_id: str,
    dispute_type: str,
    amount: str,
    reason: str,
    currency: str = "USD",
    evidence: Optional[dict] = None,
):
    import uuid

    dispute_service = _get_service("dispute_repository")
    transaction_service = _get_service("transaction_service")

    try:
        transaction = transaction_service.get_transaction(transaction_id)
    except Exception as e:
        _handle_error(e, 404)

    dispute = dispute_service.add(
        dispute_id=str(uuid.uuid4()),
        transaction_id=transaction_id,
        customer_id=customer_id,
        dispute_type=dispute_type,
        amount=Decimal(amount),
        currency=currency,
        reason=reason,
        evidence=evidence,
    )

    return {
        "id": dispute.id,
        "transaction_id": dispute.transaction_id,
        "customer_id": dispute.customer_id,
        "type": dispute.type,
        "status": dispute.status,
        "amount": str(dispute.amount),
        "currency": dispute.currency,
        "reason": dispute.reason,
        "created_at": dispute.created_at.isoformat(),
    }


@router.get("/disputes/{dispute_id}")
def get_dispute(dispute_id: str):
    dispute_service = _get_service("dispute_repository")
    dispute = dispute_service.get_by_id(dispute_id)

    if not dispute:
        _handle_error(ValueError(f"Dispute {dispute_id} not found"), 404)

    return {
        "id": dispute.id,
        "transaction_id": dispute.transaction_id,
        "customer_id": dispute.customer_id,
        "type": dispute.type,
        "status": dispute.status,
        "amount": str(dispute.amount),
        "currency": dispute.currency,
        "reason": dispute.reason,
        "resolution": dispute.resolution,
        "created_at": dispute.created_at.isoformat(),
        "resolved_at": dispute.resolved_at.isoformat() if dispute.resolved_at else None,
    }


@router.post("/disputes/{dispute_id}/resolve")
def resolve_dispute(dispute_id: str, resolution: str, resolved_by: Optional[str] = None):
    dispute_service = _get_service("dispute_repository")
    dispute = dispute_service.update_status(
        dispute_id=dispute_id,
        status="resolved",
        resolution=resolution,
        resolved_by=resolved_by,
    )

    if not dispute:
        _handle_error(ValueError(f"Dispute {dispute_id} not found"), 404)

    return {
        "id": dispute.id,
        "status": dispute.status,
        "resolution": dispute.resolution,
        "resolved_at": dispute.resolved_at.isoformat() if dispute.resolved_at else None,
    }
