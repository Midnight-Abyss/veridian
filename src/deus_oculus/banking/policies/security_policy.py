"""Security policy configuration for international banking compliance."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional


@dataclass
class PasswordPolicy:
    min_length: int = 12
    max_length: int = 128
    require_uppercase: bool = True
    require_lowercase: bool = True
    require_digits: bool = True
    require_special: bool = True
    max_age_days: int = 90
    history_count: int = 12
    lockout_threshold: int = 5
    lockout_duration_minutes: int = 30
    mfa_required: bool = True


@dataclass
class SessionPolicy:
    max_duration_minutes: int = 30
    idle_timeout_minutes: int = 15
    concurrent_sessions_max: int = 3
    require_reauth_for_sensitive: bool = True
    ip_binding: bool = False


@dataclass
class EncryptionPolicy:
    algorithm_at_rest: str = "AES-256-GCM"
    algorithm_in_transit: str = "TLS-1.3"
    key_rotation_days: int = 90
    hash_algorithm: str = "SHA-256"
    hmac_algorithm: str = "HMAC-SHA-256"
    pqc_enabled: bool = True
    pqc_algorithm: str = "ML-DSA-65"


@dataclass
class AccessControlPolicy:
    model: str = "rbac"
    least_privilege: bool = True
    segregation_of_duties: bool = True
    dual_control_threshold: float = 10000.00
    four_eyes_threshold: float = 50000.00
    max_privileged_users: int = 5
    privileged_session_recording: bool = True
    access_review_days: int = 90


@dataclass
class AuditPolicy:
    enabled: bool = True
    log_all_transactions: bool = True
    log_all_access: bool = True
    log_all_failures: bool = True
    log_all_config_changes: bool = True
    retention_days: int = 2555
    immutable: bool = True
    hash_chain: bool = True
    tamper_detection: bool = True


@dataclass
class DataProtectionPolicy:
    pci_dss_scope: bool = True
    card_data_encrypted: bool = True
    card_data_tokenized: bool = True
    pan_masking: bool = True
    cvv_never_stored: bool = True
    pii_encrypted: bool = True
    data_classification: bool = True
    dlp_enabled: bool = True
    backup_encrypted: bool = True


@dataclass
class NetworkSecurityPolicy:
    firewall_enabled: bool = True
    ids_ips_enabled: bool = True
    network_segmentation: bool = True
    dmz_required: bool = True
    allowed_protocols: list = field(default_factory=lambda: ["HTTPS", "SFTP", "SWIFT"])
    blocked_ports: list = field(default_factory=lambda: [21, 23, 25, 135, 139, 445, 3389])
    ddos_protection: bool = True
    waf_enabled: bool = True


@dataclass
class IncidentResponsePolicy:
    enabled: bool = True
    auto_block_threshold: float = 0.8
    auto_freeze_threshold: float = 0.6
    escalation_timeout_minutes: int = 15
    notification_channels: list = field(default_factory=lambda: ["email", "sms", "webhook"])
    post_incident_review: bool = True
    tabletop_exercises_quarterly: bool = True
    rto_minutes: int = 60
    rpo_minutes: int = 15


@dataclass
class VulnerabilityManagementPolicy:
    scan_frequency_days: int = 7
    critical_patch_days: int = 7
    high_patch_days: int = 30
    medium_patch_days: int = 90
    low_patch_days: int = 180
    pen_test_frequency_days: int = 90
    bug_bounty_enabled: bool = True
    sbom_required: bool = True


@dataclass
class CompliancePolicy:
    iso_27001: bool = True
    pci_dss: bool = True
    swift_csp: bool = True
    iso_20022: bool = True
    nist_csf: bool = True
    gdpr: bool = True
    sox: bool = True
    basel_iii: bool = True
    aml_kyc: bool = True
    fatf: bool = True


@dataclass
class SecurityPolicy:
    password: PasswordPolicy = field(default_factory=PasswordPolicy)
    session: SessionPolicy = field(default_factory=SessionPolicy)
    encryption: EncryptionPolicy = field(default_factory=EncryptionPolicy)
    access_control: AccessControlPolicy = field(default_factory=AccessControlPolicy)
    audit: AuditPolicy = field(default_factory=AuditPolicy)
    data_protection: DataProtectionPolicy = field(default_factory=DataProtectionPolicy)
    network_security: NetworkSecurityPolicy = field(default_factory=NetworkSecurityPolicy)
    incident_response: IncidentResponsePolicy = field(default_factory=IncidentResponsePolicy)
    vulnerability_management: VulnerabilityManagementPolicy = field(default_factory=VulnerabilityManagementPolicy)
    compliance: CompliancePolicy = field(default_factory=CompliancePolicy)
    version: str = "1.0.0"
    last_updated: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def save(self, path: str) -> None:
        Path(path).write_text(self.to_json())

    @classmethod
    def load(cls, path: str) -> "SecurityPolicy":
        data = json.loads(Path(path).read_text())
        return cls(**data)

    @classmethod
    def defaults(cls) -> "SecurityPolicy":
        return cls()

    def validate(self) -> list[str]:
        errors = []

        if self.password.min_length < 12:
            errors.append("Password min_length must be >= 12 (PCI DSS Req 8.2.3)")
        if not self.password.mfa_required:
            errors.append("MFA is required for banking systems (SWIFT CSP)")
        if self.encryption.algorithm_at_rest not in ("AES-256-GCM", "AES-256-CBC"):
            errors.append("Encryption at rest must use AES-256 (ISO 27001 A.10)")
        if self.encryption.algorithm_in_transit not in ("TLS-1.2", "TLS-1.3"):
            errors.append("Encryption in transit must use TLS 1.2+ (PCI DSS Req 4.1)")
        if self.audit.retention_days < 365:
            errors.append("Audit retention must be >= 1 year (PCI DSS Req 10.7)")
        if not self.data_protection.cvv_never_stored:
            errors.append("CVV must never be stored (PCI DSS Req 3.2)")
        if not self.access_control.segregation_of_duties:
            errors.append("Segregation of duties required (SWIFT CSP)")
        if not self.incident_response.enabled:
            errors.append("Incident response must be enabled (NIST CSF Respond)")

        return errors
