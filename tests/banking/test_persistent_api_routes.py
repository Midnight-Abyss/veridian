"""Security and persistence tests for the opt-in durable banking API."""
from __future__ import annotations

from decimal import Decimal

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from veridian.banking.account import Account
from veridian.banking.api.persistent_routes import create_persistent_banking_router
from veridian.banking.customer import Customer
from veridian.banking.enums import AccountStatus, AccountType
from veridian.banking.repositories import UnitOfWork
from veridian.banking.services.persistent_banking_service import PersistentBankingService
from veridian.config import ServiceConfig


@pytest.fixture()
def banking_api():
    config = ServiceConfig(
        jwt_secret="test-secret-that-is-at-least-thirty-two-bytes",
        jwt_issuer="veridian-tests",
        jwt_audience="veridian-banking-tests",
        allowed_tenants=("tenant-a", "tenant-b"),
        allowed_scopes=("banking:read", "banking:write"),
    )
    uow = UnitOfWork("sqlite:///:memory:")
    uow.create_tables()
    service = PersistentBankingService(uow)

    customer = Customer(
        id="customer-a",
        tenant_id="tenant-a",
        first_name="Test",
        last_name="Customer",
        email="customer-a@example.test",
    )
    service.save_customer(customer)
    service.save_account(Account(
        id="account-source",
        tenant_id="tenant-a",
        customer_id=customer.id,
        account_number="0000000001",
        type=AccountType.CHECKING,
        status=AccountStatus.ACTIVE,
        balance=Decimal("100.00"),
        available_balance=Decimal("100.00"),
        currency="USD",
    ))
    service.save_account(Account(
        id="account-destination",
        tenant_id="tenant-a",
        customer_id=customer.id,
        account_number="0000000002",
        type=AccountType.SAVINGS,
        status=AccountStatus.ACTIVE,
        currency="USD",
    ))

    app = FastAPI()
    app.include_router(create_persistent_banking_router(config, service))
    client = TestClient(app)

    def headers(tenant="tenant-a", scopes=("banking:read", "banking:write")):
        token = jwt.encode(
            {
                "sub": "test-user",
                "scope": " ".join(scopes),
                "tenant": tenant,
                "iss": config.jwt_issuer,
                "aud": config.jwt_audience,
                "exp": 4102444800,
            },
            config.jwt_secret,
            algorithm="HS256",
        )
        return {"Authorization": f"Bearer {token}", "X-Tenant-Id": tenant}

    yield client, service, headers
    uow._engine.dispose()


def test_persistent_account_read_requires_bearer_token(banking_api):
    client, _, _ = banking_api
    response = client.get("/v1/persistent-banking/accounts/account-source")
    assert response.status_code == 401


def test_persistent_account_read_enforces_scope_and_tenant(banking_api):
    client, _, headers = banking_api
    url = "/v1/persistent-banking/accounts/account-source"

    assert client.get(url, headers=headers(scopes=("banking:write",))).status_code == 403
    assert client.get(url, headers=headers(tenant="tenant-b")).status_code == 404
    assert client.get(url, headers=headers()).status_code == 200


def test_persistent_transfer_commits_and_replays_idempotently(banking_api):
    client, service, headers = banking_api
    payload = {
        "source_account_id": "account-source",
        "dest_account_id": "account-destination",
        "amount": "25.00",
        "currency": "USD",
        "description": "API integration test",
        "idempotency_key": "api-transfer-001",
    }
    first = client.post("/v1/persistent-banking/transfers", json=payload, headers=headers())
    replay = client.post("/v1/persistent-banking/transfers", json=payload, headers=headers())

    assert first.status_code == 201
    assert replay.status_code == 201
    assert replay.json()["id"] == first.json()["id"]
    assert service.get_account("tenant-a", "account-source").balance == Decimal("75.00")
    assert service.get_account("tenant-a", "account-destination").balance == Decimal("25.00")


def test_persistent_transfer_rejects_missing_write_scope(banking_api):
    client, _, headers = banking_api
    response = client.post(
        "/v1/persistent-banking/transfers",
        json={
            "source_account_id": "account-source",
            "dest_account_id": "account-destination",
            "amount": "5.00",
            "currency": "USD",
            "idempotency_key": "no-write-scope",
        },
        headers=headers(scopes=("banking:read",)),
    )
    assert response.status_code == 403
