"""Security and persistence tests for the opt-in durable banking API."""
from __future__ import annotations

from decimal import Decimal

import jwt
import pytest
from fastapi import HTTPException
from starlette.requests import Request

from veridian.banking.account import Account
from veridian.banking.api.persistent_routes import create_persistent_banking_router
from veridian.banking.api.schemas import TransferRequest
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
    customer_b = Customer(
        id="customer-b",
        tenant_id="tenant-a",
        first_name="Other",
        last_name="Customer",
        email="customer-b@example.test",
    )
    service.save_customer(customer_b)
    service.save_account(Account(
        id="account-other",
        tenant_id="tenant-a",
        customer_id=customer_b.id,
        account_number="0000000003",
        type=AccountType.CHECKING,
        status=AccountStatus.ACTIVE,
        balance=Decimal("50.00"),
        available_balance=Decimal("50.00"),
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

    router = create_persistent_banking_router(config, service)
    endpoints = {(route.path, method): route.endpoint for route in router.routes for method in route.methods}

    def headers(tenant="tenant-a", scopes=("banking:read", "banking:write"), subject="customer-a"):
        token = jwt.encode(
            {
                "sub": subject,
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

    def request(method, path, values):
        scope = {
            "type": "http", "http_version": "1.1", "method": method, "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": b"",
            "headers": [(key.lower().encode(), value.encode()) for key, value in values.items()],
            "server": ("testserver", 80), "client": ("testclient", 123), "root_path": "",
        }
        return Request(scope)

    yield endpoints, service, headers, request
    uow._engine.dispose()


def test_persistent_account_read_requires_bearer_token(banking_api):
    endpoints, _, _, request = banking_api
    endpoint = endpoints[("/v1/persistent-banking/accounts/{account_id}", "GET")]
    with pytest.raises(HTTPException) as error:
        endpoint("account-source", request("GET", "/v1/persistent-banking/accounts/account-source", {}))
    assert error.value.status_code == 401


def test_persistent_account_read_enforces_scope_and_tenant(banking_api):
    endpoints, _, headers, request = banking_api
    endpoint = endpoints[("/v1/persistent-banking/accounts/{account_id}", "GET")]
    path = "/v1/persistent-banking/accounts/account-source"

    with pytest.raises(HTTPException) as scope_error:
        endpoint("account-source", request("GET", path, headers(scopes=("banking:write",))))
    assert scope_error.value.status_code == 403

    with pytest.raises(HTTPException) as tenant_error:
        endpoint("account-source", request("GET", path, headers(tenant="tenant-b")))
    assert tenant_error.value.status_code == 404

    response = endpoint("account-source", request("GET", path, headers()))
    assert response.id == "account-source"
    assert response.balance == "100.00"

    # Tenant membership alone must not expose another customer's account.
    with pytest.raises(HTTPException) as owner_error:
        endpoint("account-source", request("GET", path, headers(subject="customer-b")))
    assert owner_error.value.status_code == 404


def test_persistent_transfer_commits_and_replays_idempotently(banking_api):
    endpoints, service, headers, request = banking_api
    endpoint = endpoints[("/v1/persistent-banking/transfers", "POST")]
    path = "/v1/persistent-banking/transfers"
    payload = TransferRequest(
        source_account_id="account-source",
        dest_account_id="account-destination",
        amount="25.00",
        currency="USD",
        description="API integration test",
        idempotency_key="api-transfer-001",
    )
    first = endpoint(payload, request("POST", path, headers()))
    replay = endpoint(payload, request("POST", path, headers()))

    assert replay.id == first.id
    assert service.get_account("tenant-a", "account-source").balance == Decimal("75.00")
    assert service.get_account("tenant-a", "account-destination").balance == Decimal("25.00")


def test_persistent_transfer_rejects_missing_write_scope(banking_api):
    endpoints, _, headers, request = banking_api
    endpoint = endpoints[("/v1/persistent-banking/transfers", "POST")]
    body = TransferRequest(
        source_account_id="account-source",
        dest_account_id="account-destination",
        amount="5.00",
        currency="USD",
        idempotency_key="no-write-scope",
    )
    with pytest.raises(HTTPException) as error:
        endpoint(body, request("POST", "/v1/persistent-banking/transfers", headers(scopes=("banking:read",))))
    assert error.value.status_code == 403


def test_persistent_app_factory_mounts_only_durable_authenticated_routes(banking_api):
    from veridian.banking.api.persistent_app import create_persistent_banking_app

    _, service, _, _ = banking_api
    config = ServiceConfig(
        jwt_secret="test-secret-that-is-at-least-thirty-two-bytes",
        jwt_issuer="veridian-tests",
        jwt_audience="veridian-banking-tests",
        allowed_tenants=("tenant-a",),
        allowed_scopes=("banking:read", "banking:write"),
    )
    app = create_persistent_banking_app(config, service)
    paths = set(app.openapi()["paths"])
    assert "/v1/persistent-banking/accounts/{account_id}" in paths
    assert "/v1/persistent-banking/transfers" in paths
    assert "/v1/banking/customers" not in paths


def test_persistent_app_factory_rejects_missing_service():
    from veridian.banking.api.persistent_app import create_persistent_banking_app

    config = ServiceConfig(
        jwt_secret="test-secret-that-is-at-least-thirty-two-bytes",
        jwt_issuer="veridian-tests",
        jwt_audience="veridian-banking-tests",
        allowed_tenants=("tenant-a",),
        allowed_scopes=("banking:read", "banking:write"),
    )
    with pytest.raises(ValueError, match="persistent banking service"):
        create_persistent_banking_app(config, None)



def test_persistent_transfer_rejects_same_tenant_non_owner(banking_api):
    endpoints, service, headers, request = banking_api
    endpoint = endpoints[("/v1/persistent-banking/transfers", "POST")]
    body = TransferRequest(
        source_account_id="account-source",
        dest_account_id="account-other",
        amount="10.00",
        currency="USD",
        idempotency_key="cross-customer-transfer",
    )
    with pytest.raises(HTTPException) as error:
        endpoint(body, request("POST", "/v1/persistent-banking/transfers", headers(subject="customer-b")))
    assert error.value.status_code == 404
    assert service.get_account("tenant-a", "account-source").balance == Decimal("100.00")
    assert service.get_account("tenant-a", "account-other").balance == Decimal("50.00")


def test_persistent_account_read_rejects_tenant_header_substitution(banking_api):
    endpoints, _, headers, request = banking_api
    endpoint = endpoints[("/v1/persistent-banking/accounts/{account_id}", "GET")]
    path = "/v1/persistent-banking/accounts/account-source"
    token_headers = headers(tenant="tenant-a")
    token_headers["X-Tenant-Id"] = "tenant-b"

    with pytest.raises(HTTPException) as error:
        endpoint("account-source", request("GET", path, token_headers))
    assert error.value.status_code == 403

    token_headers = headers(tenant="tenant-a")
    token_headers.pop("X-Tenant-Id")
    with pytest.raises(HTTPException) as missing:
        endpoint("account-source", request("GET", path, token_headers))
    assert missing.value.status_code == 400
