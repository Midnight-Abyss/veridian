"""Customer repository for database access."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..customer import Address, Customer, KYCStatus, RiskRating
from .models import CustomerModel

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class CustomerRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, customer: Customer) -> Customer:
        model = CustomerModel(
            id=customer.id,
            tenant_id=customer.tenant_id,
            external_id=customer.external_id,
            first_name=customer.first_name,
            last_name=customer.last_name,
            email=customer.email,
            phone=customer.phone,
            date_of_birth=customer.date_of_birth,
            nationality=customer.nationality,
            address=customer.address.to_dict(),
            kyc_status=customer.kyc_status.value,
            kyc_verified_at=customer.kyc_verified_at,
            kyc_expires_at=customer.kyc_expires_at,
            risk_rating=customer.risk_rating.value,
            risk_score=customer.risk_score,
            sanctions_screened=customer.sanctions_screened,
            sanctions_last_check=customer.sanctions_last_check,
            sanctions_match=customer.sanctions_match,
            pep_status=customer.pep_status,
            extra_metadata=customer.metadata,
            created_at=customer.created_at,
            updated_at=customer.updated_at,
        )
        self._session.add(model)
        return customer

    def get_by_id(self, customer_id: str) -> Customer | None:
        model = self._session.query(CustomerModel).filter_by(id=customer_id).first()
        if not model:
            return None
        return self._to_domain(model)

    def get_by_id_for_tenant(self, tenant_id: str, customer_id: str) -> Customer | None:
        model = self._session.query(CustomerModel).filter_by(tenant_id=tenant_id, id=customer_id).first()
        return self._to_domain(model) if model else None

    def get_by_email_for_tenant(self, tenant_id: str, email: str) -> Customer | None:
        """Look up a customer without crossing tenant boundaries."""
        model = self._session.query(CustomerModel).filter_by(tenant_id=tenant_id, email=email).first()
        return self._to_domain(model) if model else None

    def list_for_tenant(self, tenant_id: str, limit: int = 100, offset: int = 0) -> list[Customer]:
        models = (
            self._session.query(CustomerModel)
            .filter_by(tenant_id=tenant_id)
            .order_by(CustomerModel.created_at.desc())
            .limit(limit)
            .offset(offset)
            .all()
        )
        return [self._to_domain(model) for model in models]

    def get_by_email(self, email: str) -> Customer | None:
        model = self._session.query(CustomerModel).filter_by(email=email).first()
        if not model:
            return None
        return self._to_domain(model)

    def list(self, limit: int = 100, offset: int = 0) -> list[Customer]:
        models = self._session.query(CustomerModel).order_by(CustomerModel.created_at.desc()).limit(limit).offset(offset).all()
        return [self._to_domain(m) for m in models]

    def update_for_tenant(self, tenant_id: str, customer: Customer) -> Customer:
        model = self._session.query(CustomerModel).filter_by(tenant_id=tenant_id, id=customer.id).first()
        if not model:
            raise ValueError(f"Customer {customer.id} not found in tenant {tenant_id}")
        self._apply_update(model, customer)
        return customer

    def update(self, customer: Customer) -> Customer:
        model = self._session.query(CustomerModel).filter_by(id=customer.id).first()
        if not model:
            raise ValueError(f"Customer {customer.id} not found")

        self._apply_update(model, customer)
        return customer

    @staticmethod
    def _apply_update(model: CustomerModel, customer: Customer) -> None:
        model.first_name = customer.first_name
        model.last_name = customer.last_name
        model.email = customer.email
        model.phone = customer.phone
        model.date_of_birth = customer.date_of_birth
        model.nationality = customer.nationality
        model.address = customer.address.to_dict()
        model.kyc_status = customer.kyc_status.value
        model.kyc_verified_at = customer.kyc_verified_at
        model.kyc_expires_at = customer.kyc_expires_at
        model.risk_rating = customer.risk_rating.value
        model.risk_score = customer.risk_score
        model.sanctions_screened = customer.sanctions_screened
        model.sanctions_last_check = customer.sanctions_last_check
        model.sanctions_match = customer.sanctions_match
        model.pep_status = customer.pep_status
        model.extra_metadata = customer.metadata
        model.updated_at = customer.updated_at

    def count(self) -> int:
        result: int = self._session.query(CustomerModel).count()
        return result

    def _to_domain(self, model: CustomerModel) -> Customer:
        return Customer(
            id=model.id,
            tenant_id=model.tenant_id,
            external_id=model.external_id or "",
            first_name=model.first_name,
            last_name=model.last_name,
            email=model.email,
            phone=model.phone or "",
            date_of_birth=model.date_of_birth,
            nationality=model.nationality or "",
            address=Address.from_dict(model.address or {}),
            kyc_status=KYCStatus(model.kyc_status),
            kyc_verified_at=model.kyc_verified_at,
            kyc_expires_at=model.kyc_expires_at,
            risk_rating=RiskRating(model.risk_rating),
            risk_score=model.risk_score or 0.0,
            sanctions_screened=model.sanctions_screened,
            sanctions_last_check=model.sanctions_last_check,
            sanctions_match=model.sanctions_match,
            pep_status=model.pep_status,
            metadata=model.extra_metadata or {},
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
