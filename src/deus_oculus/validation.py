"""Request validation and sanitization middleware.

Centralizes input validation, payload size enforcement, content-type
checking, and tenant ID extraction so handlers stay focused on
business logic.

Usage:
    validator = RequestValidator(config)
    err = validator.validate_request(handler, method="POST")
    if err:
        return err  # Already sent error response
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from http.server import BaseHTTPRequestHandler


@dataclass
class ValidationError:
    """Structured validation error response."""

    status: int
    code: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


class RequestValidator:
    """Validates and extracts data from incoming HTTP requests."""

    def __init__(self, max_request_bytes: int = 1_048_576, max_batch_items: int = 100) -> None:
        self.max_request_bytes = max_request_bytes
        self.max_batch_items = max_batch_items

    def extract_tenant_id(self, handler: BaseHTTPRequestHandler) -> str | None:
        """Extract X-Tenant-Id from request headers."""
        return handler.headers.get("X-Tenant-Id")

    def validate_content_type(self, handler: BaseHTTPRequestHandler) -> ValidationError | None:
        """Ensure request has application/json content type."""
        content_type = handler.headers.get("Content-Type", "")
        if not content_type.startswith("application/json"):
            return ValidationError(
                status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                code="unsupported_media_type",
                message="Content-Type must be application/json",
            )
        return None

    def validate_content_length(self, handler: BaseHTTPRequestHandler) -> ValidationError | None:
        """Ensure request body doesn't exceed max size."""
        try:
            length = int(handler.headers.get("Content-Length", "0"))
        except (ValueError, TypeError):
            return ValidationError(
                status=HTTPStatus.BAD_REQUEST,
                code="invalid_content_length",
                message="Content-Length header is required and must be an integer",
            )
        if length > self.max_request_bytes:
            return ValidationError(
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                code="payload_too_large",
                message=f"Request body exceeds {self.max_request_bytes} bytes",
            )
        return None

    def read_json_body(self, handler: BaseHTTPRequestHandler) -> tuple[dict[str, Any] | None, ValidationError | None]:
        """Read and parse JSON body. Returns (payload, error)."""
        ct_err = self.validate_content_type(handler)
        if ct_err:
            return None, ct_err

        cl_err = self.validate_content_length(handler)
        if cl_err:
            return None, cl_err

        try:
            length = int(handler.headers.get("Content-Length", "0"))
            raw = handler.rfile.read(length)
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                return None, ValidationError(
                    status=HTTPStatus.BAD_REQUEST,
                    code="invalid_json",
                    message="Request body must be a JSON object",
                )
            return payload, None
        except json.JSONDecodeError as exc:
            return None, ValidationError(
                status=HTTPStatus.BAD_REQUEST,
                code="invalid_json",
                message=f"Invalid JSON: {exc.msg}",
            )

    def validate_batch_payload(self, payload: dict[str, Any]) -> ValidationError | None:
        """Validate batch request structure."""
        items = payload.get("items")
        if not isinstance(items, list):
            return ValidationError(
                status=HTTPStatus.BAD_REQUEST,
                code="invalid_batch",
                message="Batch payload must contain an 'items' array",
            )
        if len(items) == 0:
            return ValidationError(
                status=HTTPStatus.BAD_REQUEST,
                code="empty_batch",
                message="Batch must contain at least one item",
            )
        if len(items) > self.max_batch_items:
            return ValidationError(
                status=HTTPStatus.BAD_REQUEST,
                code="batch_too_large",
                message=f"Batch contains {len(items)} items, max is {self.max_batch_items}",
            )
        return None

    def validate_tenant_id(self, handler: BaseHTTPRequestHandler) -> tuple[str | None, ValidationError | None]:
        """Extract and validate X-Tenant-Id header. Returns (tenant_id, error)."""
        tenant_id = self.extract_tenant_id(handler)
        if not tenant_id or not tenant_id.strip():
            return None, ValidationError(
                status=HTTPStatus.BAD_REQUEST,
                code="missing_tenant",
                message="X-Tenant-Id header is required",
            )
        return tenant_id.strip(), None
