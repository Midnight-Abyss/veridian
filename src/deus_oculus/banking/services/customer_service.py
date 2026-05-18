"""Customer management service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from ..customer import Customer, CustomerError, KYCValidationError, Address


class CustomerNotFoundError(CustomerError):
    pass


class DuplicateCustomerError(CustomerError):
    pass


class CustomerService:
    def __init__(self) -> None:
        self._customers: dict[str, Customer] = {}
        self._emails: dict[str, str] = {}

    def get_customer(self, customer_id: str) -> Customer:
        if customer_id not in self._customers:
            raise CustomerNotFoundError(f"Customer {customer_id} not found")
        return self._customers[customer_id]

    def get_customer_by_email(self, email: str) -> Optional[Customer]:
        if email in self._emails:
            return self._customers[self._emails[email]]
        return None

    def create_customer(
        self,
        first_name: str,
        last_name: str,
        email: str,
        phone: Optional[str] = None,
        date_of_birth: Optional[str] = None,
        nationality: Optional[str] = None,
        external_id: Optional[str] = None,
        address: Optional[Address] = None,
    ) -> Customer:
        if email in self._emails:
            raise DuplicateCustomerError(f"Customer with email {email} already exists")

        customer_id = str(uuid.uuid4())
        customer = Customer(
            id=customer_id,
            external_id=external_id or "",
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone or "",
            date_of_birth=date_of_birth,
            nationality=nationality or "",
            address=address or Address(),
        )
        customer.validate()

        self._customers[customer_id] = customer
        self._emails[email] = customer_id
        return customer

    def update_customer(
        self,
        customer_id: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        phone: Optional[str] = None,
        address: Optional[Address] = None,
        nationality: Optional[str] = None,
    ) -> Customer:
        customer = self.get_customer(customer_id)

        if first_name is not None:
            customer.first_name = first_name
        if last_name is not None:
            customer.last_name = last_name
        if phone is not None:
            customer.phone = phone
        if address is not None:
            customer.address = address
        if nationality is not None:
            customer.nationality = nationality

        customer.validate()
        customer.updated_at = datetime.now(timezone.utc)
        return customer

    def list_customers(self, limit: int = 100) -> list[Customer]:
        return list(self._customers.values())[:limit]

    @property
    def total_customers(self) -> int:
        return len(self._customers)
