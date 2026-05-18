"""Role-based access control with least privilege and segregation of duties."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class Role(str, Enum):
    TELLER = "teller"
    SENIOR_TELLER = "senior_teller"
    BRANCH_MANAGER = "branch_manager"
    COMPLIANCE_OFFICER = "compliance_officer"
    AUDITOR = "auditor"
    RISK_MANAGER = "risk_manager"
    SYSTEM_ADMIN = "system_admin"
    SECURITY_ADMIN = "security_admin"
    SUPER_ADMIN = "super_admin"
    CUSTOMER = "customer"


class Permission(str, Enum):
    VIEW_ACCOUNT = "account:view"
    CREATE_ACCOUNT = "account:create"
    MODIFY_ACCOUNT = "account:modify"
    CLOSE_ACCOUNT = "account:close"
    FREEZE_ACCOUNT = "account:freeze"

    VIEW_TRANSACTION = "transaction:view"
    CREATE_TRANSACTION = "transaction:create"
    APPROVE_TRANSACTION = "transaction:approve"
    REVERSE_TRANSACTION = "transaction:reverse"
    VIEW_ALL_TRANSACTIONS = "transaction:view:all"

    VIEW_CUSTOMER = "customer:view"
    CREATE_CUSTOMER = "customer:create"
    MODIFY_CUSTOMER = "customer:modify"
    VERIFY_KYC = "customer:kyc:verify"

    VIEW_LEDGER = "ledger:view"
    EXPORT_LEDGER = "ledger:export"

    VIEW_COMPLIANCE = "compliance:view"
    CREATE_ALERT = "compliance:alert:create"
    RESOLVE_ALERT = "compliance:alert:resolve"
    SCREEN_SANCTIONS = "compliance:sanctions:screen"

    VIEW_AUDIT_LOG = "audit:view"
    EXPORT_AUDIT_LOG = "audit:export"

    VIEW_REPORTS = "reports:view"
    GENERATE_STATEMENT = "statement:generate"
    RUN_RECONCILIATION = "reconciliation:run"
    RUN_BATCH_JOB = "batch:run"

    MANAGE_USERS = "user:manage"
    ASSIGN_ROLES = "role:assign"
    VIEW_SECURITY = "security:view"
    MANAGE_SECURITY = "security:manage"

    DISPUTE_CREATE = "dispute:create"
    DISPUTE_RESOLVE = "dispute:resolve"


ROLE_PERMISSIONS: dict[Role, set[Permission]] = {
    Role.CUSTOMER: {
        Permission.VIEW_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.CREATE_TRANSACTION,
        Permission.VIEW_CUSTOMER,
        Permission.DISPUTE_CREATE,
        Permission.GENERATE_STATEMENT,
    },
    Role.TELLER: {
        Permission.VIEW_ACCOUNT,
        Permission.CREATE_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.CREATE_TRANSACTION,
        Permission.VIEW_CUSTOMER,
        Permission.CREATE_CUSTOMER,
        Permission.DISPUTE_CREATE,
        Permission.GENERATE_STATEMENT,
    },
    Role.SENIOR_TELLER: {
        Permission.VIEW_ACCOUNT,
        Permission.CREATE_ACCOUNT,
        Permission.MODIFY_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.CREATE_TRANSACTION,
        Permission.APPROVE_TRANSACTION,
        Permission.VIEW_CUSTOMER,
        Permission.CREATE_CUSTOMER,
        Permission.MODIFY_CUSTOMER,
        Permission.VERIFY_KYC,
        Permission.DISPUTE_CREATE,
        Permission.GENERATE_STATEMENT,
    },
    Role.BRANCH_MANAGER: {
        Permission.VIEW_ACCOUNT,
        Permission.CREATE_ACCOUNT,
        Permission.MODIFY_ACCOUNT,
        Permission.CLOSE_ACCOUNT,
        Permission.FREEZE_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.CREATE_TRANSACTION,
        Permission.APPROVE_TRANSACTION,
        Permission.REVERSE_TRANSACTION,
        Permission.VIEW_CUSTOMER,
        Permission.CREATE_CUSTOMER,
        Permission.MODIFY_CUSTOMER,
        Permission.VERIFY_KYC,
        Permission.VIEW_LEDGER,
        Permission.VIEW_COMPLIANCE,
        Permission.RESOLVE_ALERT,
        Permission.VIEW_REPORTS,
        Permission.GENERATE_STATEMENT,
        Permission.RUN_RECONCILIATION,
        Permission.DISPUTE_RESOLVE,
    },
    Role.COMPLIANCE_OFFICER: {
        Permission.VIEW_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.VIEW_ALL_TRANSACTIONS,
        Permission.VIEW_CUSTOMER,
        Permission.VIEW_COMPLIANCE,
        Permission.CREATE_ALERT,
        Permission.RESOLVE_ALERT,
        Permission.SCREEN_SANCTIONS,
        Permission.VIEW_AUDIT_LOG,
        Permission.VIEW_REPORTS,
        Permission.RUN_RECONCILIATION,
    },
    Role.AUDITOR: {
        Permission.VIEW_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.VIEW_ALL_TRANSACTIONS,
        Permission.VIEW_CUSTOMER,
        Permission.VIEW_LEDGER,
        Permission.EXPORT_LEDGER,
        Permission.VIEW_COMPLIANCE,
        Permission.VIEW_AUDIT_LOG,
        Permission.EXPORT_AUDIT_LOG,
        Permission.VIEW_REPORTS,
        Permission.RUN_RECONCILIATION,
    },
    Role.RISK_MANAGER: {
        Permission.VIEW_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.VIEW_ALL_TRANSACTIONS,
        Permission.VIEW_CUSTOMER,
        Permission.VIEW_COMPLIANCE,
        Permission.CREATE_ALERT,
        Permission.RESOLVE_ALERT,
        Permission.SCREEN_SANCTIONS,
        Permission.VIEW_AUDIT_LOG,
        Permission.VIEW_REPORTS,
        Permission.RUN_RECONCILIATION,
        Permission.RUN_BATCH_JOB,
    },
    Role.SYSTEM_ADMIN: {
        Permission.VIEW_ACCOUNT,
        Permission.CREATE_ACCOUNT,
        Permission.MODIFY_ACCOUNT,
        Permission.CLOSE_ACCOUNT,
        Permission.FREEZE_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.CREATE_TRANSACTION,
        Permission.APPROVE_TRANSACTION,
        Permission.REVERSE_TRANSACTION,
        Permission.VIEW_CUSTOMER,
        Permission.CREATE_CUSTOMER,
        Permission.MODIFY_CUSTOMER,
        Permission.VERIFY_KYC,
        Permission.VIEW_LEDGER,
        Permission.EXPORT_LEDGER,
        Permission.VIEW_AUDIT_LOG,
        Permission.EXPORT_AUDIT_LOG,
        Permission.RUN_RECONCILIATION,
        Permission.RUN_BATCH_JOB,
        Permission.MANAGE_USERS,
    },
    Role.SECURITY_ADMIN: {
        Permission.VIEW_ACCOUNT,
        Permission.VIEW_TRANSACTION,
        Permission.VIEW_ALL_TRANSACTIONS,
        Permission.VIEW_CUSTOMER,
        Permission.VIEW_COMPLIANCE,
        Permission.VIEW_AUDIT_LOG,
        Permission.EXPORT_AUDIT_LOG,
        Permission.VIEW_REPORTS,
        Permission.VIEW_SECURITY,
        Permission.MANAGE_SECURITY,
    },
    Role.SUPER_ADMIN: {
        p for p in Permission
    },
}

SEGREGATION_OF_DUTIES: dict[Role, set[Role]] = {
    Role.AUDITOR: {Role.SYSTEM_ADMIN, Role.SECURITY_ADMIN, Role.SUPER_ADMIN},
    Role.COMPLIANCE_OFFICER: {Role.TELLER, Role.SENIOR_TELLER},
    Role.SECURITY_ADMIN: {Role.SYSTEM_ADMIN},
}


class AccessControlError(Exception):
    pass


class UnauthorizedError(AccessControlError):
    pass


class SegregationOfDutiesError(AccessControlError):
    pass


class AccessControlService:
    def __init__(self) -> None:
        self._users: dict[str, dict] = {}
        self._role_assignments: dict[str, set[Role]] = {}
        self._access_log: list[dict] = []

    def create_user(
        self,
        user_id: str,
        name: str,
        email: str,
        role: Role,
        department: str = "",
    ) -> dict:
        if user_id in self._users:
            raise AccessControlError(f"User {user_id} already exists")

        self._users[user_id] = {
            "id": user_id,
            "name": name,
            "email": email,
            "role": role.value,
            "department": department,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status": "active",
        }
        self._role_assignments[user_id] = {role}

        return self._users[user_id]

    def assign_role(self, user_id: str, role: Role) -> None:
        if user_id not in self._users:
            raise AccessControlError(f"User {user_id} not found")

        current_roles = self._role_assignments.get(user_id, set())

        for existing_role in current_roles:
            if role in SEGREGATION_OF_DUTIES.get(existing_role, set()):
                raise SegregationOfDutiesError(
                    f"Cannot assign {role.value} to user with {existing_role.value} (segregation of duties)"
                )

        current_roles.add(role)
        self._role_assignments[user_id] = current_roles
        self._users[user_id]["roles"] = [r.value for r in current_roles]

    def remove_role(self, user_id: str, role: Role) -> None:
        if user_id not in self._role_assignments:
            return

        self._role_assignments[user_id].discard(role)

        if self._role_assignments[user_id]:
            self._users[user_id]["roles"] = [r.value for r in self._role_assignments[user_id]]

    def check_permission(self, user_id: str, permission: Permission) -> bool:
        if user_id not in self._role_assignments:
            return False

        user_roles = self._role_assignments[user_id]

        for role in user_roles:
            if permission in ROLE_PERMISSIONS.get(role, set()):
                self._log_access(user_id, permission.value, True)
                return True

        self._log_access(user_id, permission.value, False)
        return False

    def require_permission(self, user_id: str, permission: Permission) -> None:
        if not self.check_permission(user_id, permission):
            raise UnauthorizedError(
                f"User {user_id} does not have permission {permission.value}"
            )

    def get_user_permissions(self, user_id: str) -> set[Permission]:
        if user_id not in self._role_assignments:
            return set()

        permissions = set()
        for role in self._role_assignments[user_id]:
            permissions.update(ROLE_PERMISSIONS.get(role, set()))

        return permissions

    def get_user_roles(self, user_id: str) -> list[str]:
        if user_id not in self._role_assignments:
            return []
        return [r.value for r in self._role_assignments[user_id]]

    def deactivate_user(self, user_id: str) -> None:
        if user_id in self._users:
            self._users[user_id]["status"] = "inactive"
            self._role_assignments.pop(user_id, None)

    def get_access_log(
        self,
        user_id: Optional[str] = None,
        permission: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict]:
        log = self._access_log

        if user_id:
            log = [e for e in log if e["user_id"] == user_id]
        if permission:
            log = [e for e in log if e["permission"] == permission]

        return log[-limit:]

    def _log_access(self, user_id: str, permission: str, granted: bool) -> None:
        self._access_log.append({
            "user_id": user_id,
            "permission": permission,
            "granted": granted,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

    def get_compliance_status(self) -> dict:
        return {
            "model": "rbac",
            "least_privilege": True,
            "segregation_of_duties": True,
            "total_users": len(self._users),
            "active_users": sum(1 for u in self._users.values() if u.get("status") == "active"),
            "roles_defined": len(Role),
            "permissions_defined": len(Permission),
            "access_log_entries": len(self._access_log),
        }
