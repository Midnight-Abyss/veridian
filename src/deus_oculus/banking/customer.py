"""Customer domain model with KYC/AML compliance."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .enums import KYCStatus, RiskRating


class CustomerError(Exception):
    pass


class KYCValidationError(CustomerError):
    pass


EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
PHONE_RE = re.compile(r"^\+?[1-9]\d{1,14}$")


@dataclass
class Address:
    street: str = ""
    city: str = ""
    state: str = ""
    postal_code: str = ""
    country: str = ""

    def to_dict(self) -> dict:
        return {
            "street": self.street,
            "city": self.city,
            "state": self.state,
            "postal_code": self.postal_code,
            "country": self.country,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Address":
        return cls(
            street=data.get("street", ""),
            city=data.get("city", ""),
            state=data.get("state", ""),
            postal_code=data.get("postal_code", ""),
            country=data.get("country", ""),
        )


@dataclass
class Customer:
    id: str
    external_id: str = ""
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    phone: str = ""
    date_of_birth: Optional[str] = None
    nationality: str = ""
    address: Address = field(default_factory=Address)
    kyc_status: KYCStatus = KYCStatus.NOT_STARTED
    kyc_verified_at: Optional[datetime] = None
    kyc_expires_at: Optional[datetime] = None
    risk_rating: RiskRating = RiskRating.LOW
    risk_score: float = 0.0
    sanctions_screened: bool = False
    sanctions_last_check: Optional[datetime] = None
    sanctions_match: bool = False
    pep_status: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict = field(default_factory=dict)

    def validate(self) -> None:
        if not self.first_name.strip():
            raise KYCValidationError("First name is required")
        if not self.last_name.strip():
            raise KYCValidationError("Last name is required")
        if self.email and not EMAIL_RE.match(self.email):
            raise KYCValidationError("Invalid email format")
        if self.phone and not PHONE_RE.match(self.phone):
            raise KYCValidationError("Invalid phone format")

    def is_kyc_verified(self) -> bool:
        if self.kyc_status != KYCStatus.VERIFIED:
            return False
        if self.kyc_expires_at and datetime.now(timezone.utc) > self.kyc_expires_at:
            return False
        return True

    def can_open_account(self) -> bool:
        return self.is_kyc_verified() and not self.sanctions_match

    def requires_enhanced_due_diligence(self) -> bool:
        if self.pep_status:
            return True
        if self.risk_rating in (RiskRating.HIGH, RiskRating.CRITICAL):
            return True
        if self.sanctions_match:
            return True
        return False

    def complete_kyc(self, verified: bool = True) -> None:
        if verified:
            self.kyc_status = KYCStatus.VERIFIED
            self.kyc_verified_at = datetime.now(timezone.utc)
            self.kyc_expires_at = datetime.now(timezone.utc).replace(year=datetime.now(timezone.utc).year + 1)
        else:
            self.kyc_status = KYCStatus.REJECTED

    def start_kyc(self) -> None:
        if self.kyc_status == KYCStatus.REJECTED:
            raise KYCValidationError("Cannot restart KYC for rejected customer")
        self.kyc_status = KYCStatus.PENDING

    def expire_kyc(self) -> None:
        self.kyc_status = KYCStatus.EXPIRED
        self.kyc_expires_at = None

    def screen_sanctions(self, match_found: bool = False) -> None:
        self.sanctions_screened = True
        self.sanctions_last_check = datetime.now(timezone.utc)
        self.sanctions_match = match_found
        if match_found:
            self.risk_rating = RiskRating.CRITICAL

    def update_risk_rating(self, score: float) -> None:
        self.risk_score = score
        if score >= 0.8:
            self.risk_rating = RiskRating.CRITICAL
        elif score >= 0.6:
            self.risk_rating = RiskRating.HIGH
        elif score >= 0.3:
            self.risk_rating = RiskRating.MEDIUM
        else:
            self.risk_rating = RiskRating.LOW

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "external_id": self.external_id,
            "first_name": self.first_name,
            "last_name": self.last_name,
            "email": self.email,
            "phone": self.phone,
            "date_of_birth": self.date_of_birth,
            "nationality": self.nationality,
            "address": self.address.to_dict(),
            "kyc_status": self.kyc_status.value,
            "kyc_verified_at": self.kyc_verified_at.isoformat() if self.kyc_verified_at else None,
            "kyc_expires_at": self.kyc_expires_at.isoformat() if self.kyc_expires_at else None,
            "risk_rating": self.risk_rating.value,
            "risk_score": self.risk_score,
            "sanctions_screened": self.sanctions_screened,
            "sanctions_last_check": self.sanctions_last_check.isoformat() if self.sanctions_last_check else None,
            "sanctions_match": self.sanctions_match,
            "pep_status": self.pep_status,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }
