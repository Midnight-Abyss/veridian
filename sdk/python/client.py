"""Auto-generated Deus Oculus API client.

Generated from OpenAPI 0.1.0.
Title: Deus Oculus Decision API
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.request import Request, urlopen


@dataclass
class DeusOculusClient:
    """Minimal typed client for the Deus Oculus Decision API."""

    base_url: str
    jwt_token: str = ""
    api_key: str = ""
    timeout: int = 30

    def _headers(self, tenant_id: str) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "X-Tenant-Id": tenant_id,
        }
        if self.jwt_token:
            headers["Authorization"] = f"Bearer {self.jwt_token}"
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def _request(self, method: str, path: str, headers: dict[str, str], body: dict | None = None) -> dict[str, Any]:
        data = json.dumps(body).encode() if body else None
        req = Request(f"{self.base_url}{path}", data=data, headers=headers, method=method)
        with urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read())

    def liveness(self, tenant_id: str = "", **params: Any) -> dict[str, Any]:
        """GET /health — Liveness"""
        qs = "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
        url = "/health" + (f"?{qs}" if qs else "")
        return self._request("GET", url, self._headers(tenant_id))

    def readiness(self, tenant_id: str = "", **params: Any) -> dict[str, Any]:
        """GET /ready — Readiness"""
        qs = "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
        url = "/ready" + (f"?{qs}" if qs else "")
        return self._request("GET", url, self._headers(tenant_id))

    def prometheus_metrics(self, tenant_id: str = "", **params: Any) -> dict[str, Any]:
        """GET /metrics — Prometheus metrics"""
        qs = "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
        url = "/metrics" + (f"?{qs}" if qs else "")
        return self._request("GET", url, self._headers(tenant_id))

    def evaluate_transaction(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST /v1/decisions — Evaluate transaction"""
        return self._request("POST", "/v1/decisions", self._headers(tenant_id), payload)

    def fetch_decision_by_transactionid(self, tenant_id: str = "", **params: Any) -> dict[str, Any]:
        """GET /v1/decisions — Fetch decision by transactionId"""
        qs = "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
        url = "/v1/decisions" + (f"?{qs}" if qs else "")
        return self._request("GET", url, self._headers(tenant_id))

    def list_recent_decisions(self, tenant_id: str = "", **params: Any) -> dict[str, Any]:
        """GET /v1/decisions/recent — List recent decisions"""
        qs = "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
        url = "/v1/decisions/recent" + (f"?{qs}" if qs else "")
        return self._request("GET", url, self._headers(tenant_id))

    def openapi_document(self, tenant_id: str = "", **params: Any) -> dict[str, Any]:
        """GET /openapi.json — OpenAPI document"""
        qs = "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
        url = "/openapi.json" + (f"?{qs}" if qs else "")
        return self._request("GET", url, self._headers(tenant_id))

    def list_recent_audit_events(self, tenant_id: str = "", **params: Any) -> dict[str, Any]:
        """GET /v1/audit/recent — List recent audit events"""
        qs = "&".join(f"{k}={v}" for k, v in params.items()) if params else ""
        url = "/v1/audit/recent" + (f"?{qs}" if qs else "")
        return self._request("GET", url, self._headers(tenant_id))

    def evaluate_a_batch_of_transactions(self, tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST /v1/decisions/batch — Evaluate a batch of transactions"""
        return self._request("POST", "/v1/decisions/batch", self._headers(tenant_id), payload)

