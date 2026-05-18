"""Tests for banking compliance modules."""

from decimal import Decimal
from datetime import datetime, timezone

import pytest

from deus_oculus.banking.policies.security_policy import SecurityPolicy
from deus_oculus.banking.security.access_control import AccessControlService, Permission, Role, SegregationOfDutiesError
from deus_oculus.banking.security.encryption import EncryptionService
from deus_oculus.banking.iso20022.messaging import ISO20022MessageBuilder, ISO20022Party, ISO20022Account, ISO20022Transaction
from deus_oculus.banking.incident.response import (
    IncidentResponseService,
    IncidentSeverity,
    IncidentStatus,
    IncidentType,
    SecurityMonitoringService,
)
from deus_oculus.banking.vulnerability.management import (
    VulnerabilityManagementService,
    VulnerabilitySeverity,
    VulnerabilityStatus,
)


class TestSecurityPolicy:
    def test_default_policy(self):
        policy = SecurityPolicy.defaults()
        assert policy.password.min_length == 12
        assert policy.password.mfa_required is True
        assert policy.encryption.algorithm_at_rest == "AES-256-GCM"
        assert policy.encryption.algorithm_in_transit == "TLS-1.3"
        assert policy.audit.retention_days == 2555
        assert policy.data_protection.cvv_never_stored is True
        assert policy.access_control.segregation_of_duties is True
        assert policy.compliance.iso_27001 is True
        assert policy.compliance.pci_dss is True
        assert policy.compliance.swift_csp is True
        assert policy.compliance.iso_20022 is True
        assert policy.compliance.nist_csf is True

    def test_policy_validation(self):
        policy = SecurityPolicy.defaults()
        errors = policy.validate()
        assert len(errors) == 0

    def test_weak_password_policy_validation(self):
        from deus_oculus.banking.policies.security_policy import PasswordPolicy
        policy = SecurityPolicy(
            password=PasswordPolicy(min_length=6, mfa_required=False),
        )
        errors = policy.validate()
        assert any("min_length" in e for e in errors)
        assert any("MFA" in e for e in errors)


class TestAccessControl:
    def test_create_user(self):
        service = AccessControlService()
        user = service.create_user("user-1", "John Doe", "john@example.com", Role.TELLER)
        assert user["id"] == "user-1"
        assert user["role"] == "teller"

    def test_check_permission(self):
        service = AccessControlService()
        service.create_user("user-1", "John Doe", "john@example.com", Role.TELLER)

        assert service.check_permission("user-1", Permission.VIEW_ACCOUNT) is True
        assert service.check_permission("user-1", Permission.CLOSE_ACCOUNT) is False

    def test_require_permission(self):
        service = AccessControlService()
        service.create_user("user-1", "John Doe", "john@example.com", Role.TELLER)

        service.require_permission("user-1", Permission.VIEW_ACCOUNT)

        with pytest.raises(Exception):
            service.require_permission("user-1", Permission.CLOSE_ACCOUNT)

    def test_segregation_of_duties(self):
        service = AccessControlService()
        service.create_user("user-1", "John Doe", "john@example.com", Role.AUDITOR)

        with pytest.raises(SegregationOfDutiesError):
            service.assign_role("user-1", Role.SYSTEM_ADMIN)

    def test_get_user_permissions(self):
        service = AccessControlService()
        service.create_user("user-1", "John Doe", "john@example.com", Role.BRANCH_MANAGER)

        permissions = service.get_user_permissions("user-1")
        assert Permission.VIEW_ACCOUNT in permissions
        assert Permission.CLOSE_ACCOUNT in permissions
        assert Permission.FREEZE_ACCOUNT in permissions

    def test_access_log(self):
        service = AccessControlService()
        service.create_user("user-1", "John Doe", "john@example.com", Role.TELLER)

        service.check_permission("user-1", Permission.VIEW_ACCOUNT)
        service.check_permission("user-1", Permission.CLOSE_ACCOUNT)

        log = service.get_access_log(user_id="user-1")
        assert len(log) == 2
        assert log[0]["granted"] is True
        assert log[1]["granted"] is False


class TestEncryption:
    def test_encrypt_decrypt(self):
        service = EncryptionService()
        plaintext = "sensitive-banking-data"

        encrypted = service.encrypt(plaintext)
        assert encrypted["algorithm"] in ("AES-256-GCM", "fallback-xor")

        decrypted = service.decrypt(encrypted)
        assert decrypted == plaintext

    def test_hash_data(self):
        service = EncryptionService()
        hash1 = service.hash_data("test-data")
        hash2 = service.hash_data("test-data")
        assert hash1 == hash2
        assert len(hash1) == 64

    def test_hmac_sign_verify(self):
        service = EncryptionService()
        data = "transaction-payload"
        signature = service.hmac_sign(data)
        assert service.hmac_verify(data, signature) is True
        assert service.hmac_verify("tampered-data", signature) is False

    def test_key_rotation(self):
        service = EncryptionService()
        old_version = service.key_version

        service.rotate_key()
        assert service.key_version == old_version + 1

    def test_mask_pan(self):
        service = EncryptionService()
        assert service.mask_pan("4111111111111111") == "4111********1111"

    def test_mask_pii(self):
        service = EncryptionService()
        assert service.mask_pii("john@example.com") == "**************om"


class TestISO20022:
    def test_build_pacs008(self):
        builder = ISO20022MessageBuilder()

        tx = ISO20022Transaction(
            amount=Decimal("1000.00"),
            currency="USD",
            debtor=ISO20022Party(name="John Doe", id="DEBTOR1", country="US"),
            creditor=ISO20022Party(name="Jane Smith", id="CREDITOR1", country="US"),
            debtor_account=ISO20022Account(account_number="1234567890"),
            creditor_account=ISO20022Account(account_number="0987654321"),
            remittance_info="Payment for services",
        )

        xml = builder.build_pacs008(tx)
        assert "<Document" in xml
        assert "pacs.008.001.02" in xml
        assert "1000.00" in xml
        assert "John Doe" in xml
        assert "Jane Smith" in xml

    def test_validate_message(self):
        builder = ISO20022MessageBuilder()

        tx = ISO20022Transaction(
            amount=Decimal("1000.00"),
            currency="USD",
            debtor=ISO20022Party(name="John Doe", id="DEBTOR1", country="US"),
            creditor=ISO20022Party(name="Jane Smith", id="CREDITOR1", country="US"),
        )

        xml = builder.build_pacs008(tx)
        errors = builder.validate_message(xml)
        assert len(errors) == 0

    def test_validate_invalid_message(self):
        builder = ISO20022MessageBuilder()
        errors = builder.validate_message("<invalid>xml</invalid>")
        assert len(errors) > 0


class TestIncidentResponse:
    def test_create_incident(self):
        service = IncidentResponseService()

        incident = service.create_incident(
            incident_type=IncidentType.UNAUTHORIZED_ACCESS,
            severity=IncidentSeverity.HIGH,
            title="Unauthorized access detected",
            description="Multiple failed login attempts from unknown IP",
        )

        assert incident.status == IncidentStatus.DETECTED
        assert incident.severity == IncidentSeverity.HIGH

    def test_incident_lifecycle(self):
        service = IncidentResponseService()

        incident = service.create_incident(
            incident_type=IncidentType.FRAUD,
            severity=IncidentSeverity.CRITICAL,
            title="Fraudulent transaction detected",
        )

        service.triage_incident(incident.id, "analyst-1")
        assert incident.status == IncidentStatus.TRIAGED

        service.contain_incident(incident.id, ["froze account", "blocked IP"])
        assert incident.status == IncidentStatus.CONTAINED

        service.resolve_incident(incident.id, "Compromised credentials")
        assert incident.status == IncidentStatus.RESOLVED

        service.close_incident(incident.id)
        assert incident.status == IncidentStatus.CLOSED

    def test_incident_metrics(self):
        service = IncidentResponseService()

        service.create_incident(
            incident_type=IncidentType.FRAUD,
            severity=IncidentSeverity.CRITICAL,
            title="Test incident",
        )

        metrics = service.get_metrics()
        assert metrics["total_incidents"] == 1
        assert metrics["open_incidents"] == 1


class TestSecurityMonitoring:
    def test_add_rule(self):
        service = SecurityMonitoringService()

        service.add_rule(
            rule_id="rule-1",
            name="Large transaction alert",
            condition="large_transaction",
            severity=IncidentSeverity.HIGH,
            incident_type=IncidentType.SUSPICIOUS_TRANSACTION,
        )

        rules = service.get_rules()
        assert len(rules) == 1
        assert rules[0]["enabled"] is True

    def test_trigger_rule(self):
        service = SecurityMonitoringService()

        service.add_rule(
            rule_id="rule-1",
            name="Large transaction alert",
            condition="large_transaction",
            severity=IncidentSeverity.HIGH,
            incident_type=IncidentType.SUSPICIOUS_TRANSACTION,
        )

        event = {"amount": 15000, "account_id": "acc-1"}
        incident = service.evaluate_event(event)

        assert incident is not None
        assert incident.severity == IncidentSeverity.HIGH

    def test_no_trigger(self):
        service = SecurityMonitoringService()

        service.add_rule(
            rule_id="rule-1",
            name="Large transaction alert",
            condition="large_transaction",
            severity=IncidentSeverity.HIGH,
            incident_type=IncidentType.SUSPICIOUS_TRANSACTION,
        )

        event = {"amount": 500, "account_id": "acc-1"}
        incident = service.evaluate_event(event)

        assert incident is None


class TestVulnerabilityManagement:
    def test_add_vulnerability(self):
        service = VulnerabilityManagementService()

        vuln = service.add_vulnerability(
            title="SQL Injection in login endpoint",
            description="Unsanitized input in login form",
            severity=VulnerabilitySeverity.CRITICAL,
            cvss_score=9.8,
            cve_id="CVE-2024-1234",
        )

        assert vuln.severity == VulnerabilitySeverity.CRITICAL
        assert vuln.cvss_score == 9.8
        assert vuln.sla_deadline is not None

    def test_vulnerability_lifecycle(self):
        service = VulnerabilityManagementService()

        vuln = service.add_vulnerability(
            title="Test vulnerability",
            description="Test",
            severity=VulnerabilitySeverity.HIGH,
            cvss_score=7.5,
        )

        service.update_status(vuln.id, VulnerabilityStatus.REMEDIATING, "dev-1")
        assert vuln.status == VulnerabilityStatus.REMEDIATING

        service.update_status(vuln.id, VulnerabilityStatus.VERIFIED)
        assert vuln.verified_date is not None

        service.update_status(vuln.id, VulnerabilityStatus.CLOSED)
        assert vuln.closed_date is not None

    def test_patch_management(self):
        service = VulnerabilityManagementService()

        vuln = service.add_vulnerability(
            title="Test vulnerability",
            description="Test",
            severity=VulnerabilitySeverity.HIGH,
            cvss_score=7.5,
        )

        patch = service.add_patch(vuln.id, "security-patch", "v1.2.3")
        assert patch.status == "pending"

        service.apply_patch(patch.id, "admin-1", "All tests passed")
        assert patch.status == "applied"
        assert patch.tested is True

    def test_vulnerability_metrics(self):
        service = VulnerabilityManagementService()

        service.add_vulnerability(
            title="Critical vuln",
            description="Test",
            severity=VulnerabilitySeverity.CRITICAL,
            cvss_score=9.8,
        )

        service.add_vulnerability(
            title="High vuln",
            description="Test",
            severity=VulnerabilitySeverity.HIGH,
            cvss_score=7.5,
        )

        metrics = service.get_metrics()
        assert metrics["total_vulnerabilities"] == 2
        assert metrics["critical_open"] == 1
        assert metrics["high_open"] == 1
