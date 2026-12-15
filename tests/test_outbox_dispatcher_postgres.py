"""PostgreSQL laboratory validation for the transactional outbox dispatcher."""
from __future__ import annotations

import os
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from veridian.banking.account import Account
from veridian.banking.customer import Customer
from veridian.banking.enums import AccountStatus, AccountType
from veridian.banking.repositories.outbox_repository import OutboxEventModel
from veridian.banking.repositories.unit_of_work import UnitOfWork
from veridian.banking.services.outbox_dispatcher import OutboxDispatcher
from veridian.banking.services.persistent_banking_service import PersistentBankingService


DB_URL = os.getenv("VERIDIAN_DB_URL", "")
pytestmark = pytest.mark.skipif(not DB_URL, reason="VERIDIAN_DB_URL not set")


def test_postgres_outbox_dispatcher_commits_delivery_with_tenant_context():
    suffix = uuid.uuid4().hex
    tenant_id = f"outbox-lab-{suffix}"
    customer_id = str(uuid.uuid4())
    source_id = str(uuid.uuid4())
    destination_id = str(uuid.uuid4())
    account_base = str(uuid.uuid4().int % 10**10).zfill(10)

    uow = UnitOfWork(DB_URL)
    service = PersistentBankingService(uow)
    try:
        service.save_customer(Customer(
            id=customer_id,
            tenant_id=tenant_id,
            first_name="Outbox",
            last_name="Lab",
            email=f"{customer_id}@example.test",
        ))
        service.save_account(Account(
            id=source_id,
            tenant_id=tenant_id,
            customer_id=customer_id,
            account_number=account_base,
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
            balance=Decimal("100.00"),
            available_balance=Decimal("100.00"),
            currency="USD",
        ))
        service.save_account(Account(
            id=destination_id,
            tenant_id=tenant_id,
            customer_id=customer_id,
            account_number=str((int(account_base) + 1) % 10**10).zfill(10),
            type=AccountType.SAVINGS,
            status=AccountStatus.ACTIVE,
            currency="USD",
        ))
        transaction = service.transfer(
            tenant_id,
            f"outbox-transfer-{suffix}",
            source_id,
            destination_id,
            Decimal("7.25"),
        )

        delivered = []
        dispatcher = OutboxDispatcher(
            uow,
            {"transfer.completed": delivered.append},
            worker_id=f"pg-worker-{suffix}",
        )
        result = dispatcher.dispatch_batch(tenant_id)

        assert result["claimed"] == 1
        assert result["delivered"] == 1
        assert delivered[0]["tenant_id"] == tenant_id
        assert delivered[0]["aggregate_id"] == transaction.id

        with uow.begin(tenant_id=tenant_id) as active:
            event = active.session.scalar(
                select(OutboxEventModel).where(
                    OutboxEventModel.tenant_id == tenant_id,
                    OutboxEventModel.aggregate_id == transaction.id,
                )
            )
            assert event is not None
            assert event.status == "delivered"
            assert event.delivered_at is not None
            assert event.locked_by is None
    finally:
        uow._engine.dispose()
