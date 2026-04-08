"""Tests for the request validation module."""

from __future__ import annotations

import json
from http import HTTPStatus
from unittest.mock import MagicMock
from io import BytesIO

from deus_oculus.validation import RequestValidator, ValidationError


def _mock_handler(
    content_type: str = "application/json",
    content_length: int | None = None,
    body: bytes = b"{}",
    tenant_id: str | None = None,
) -> MagicMock:
    handler = MagicMock()
    headers = {"Content-Type": content_type}
    if content_length is not None:
        headers["Content-Length"] = str(content_length)
    else:
        headers["Content-Length"] = str(len(body))
    if tenant_id:
        headers["X-Tenant-Id"] = tenant_id
    handler.headers = headers
    handler.rfile = BytesIO(body)
    return handler


class TestRequestValidator:
    def test_validate_content_type_ok(self):
        v = RequestValidator()
        h = _mock_handler(content_type="application/json")
        assert v.validate_content_type(h) is None

    def test_validate_content_type_wrong(self):
        v = RequestValidator()
        h = _mock_handler(content_type="text/plain")
        err = v.validate_content_type(h)
        assert err is not None
        assert err.code == "unsupported_media_type"

    def test_validate_content_length_ok(self):
        v = RequestValidator(max_request_bytes=1000)
        h = _mock_handler(content_length=500)
        assert v.validate_content_length(h) is None

    def test_validate_content_length_too_large(self):
        v = RequestValidator(max_request_bytes=100)
        h = _mock_handler(content_length=200)
        err = v.validate_content_length(h)
        assert err is not None
        assert err.code == "payload_too_large"

    def test_read_json_body_valid(self):
        body = json.dumps({"key": "value"}).encode()
        v = RequestValidator()
        h = _mock_handler(body=body)
        payload, err = v.read_json_body(h)
        assert err is None
        assert payload == {"key": "value"}

    def test_read_json_body_invalid_json(self):
        v = RequestValidator()
        h = _mock_handler(body=b"not json")
        payload, err = v.read_json_body(h)
        assert err is not None
        assert err.code == "invalid_json"

    def test_read_json_body_array_rejected(self):
        v = RequestValidator()
        h = _mock_handler(body=b"[1,2,3]")
        payload, err = v.read_json_body(h)
        assert err is not None
        assert err.code == "invalid_json"

    def test_validate_batch_ok(self):
        v = RequestValidator(max_batch_items=10)
        err = v.validate_batch_payload({"items": [{"a": 1}]})
        assert err is None

    def test_validate_batch_empty(self):
        v = RequestValidator()
        err = v.validate_batch_payload({"items": []})
        assert err is not None
        assert err.code == "empty_batch"

    def test_validate_batch_too_large(self):
        v = RequestValidator(max_batch_items=2)
        err = v.validate_batch_payload({"items": [1, 2, 3]})
        assert err is not None
        assert err.code == "batch_too_large"

    def test_validate_tenant_id_present(self):
        v = RequestValidator()
        h = _mock_handler(tenant_id="t1")
        tid, err = v.validate_tenant_id(h)
        assert err is None
        assert tid == "t1"

    def test_validate_tenant_id_missing(self):
        v = RequestValidator()
        h = _mock_handler()
        tid, err = v.validate_tenant_id(h)
        assert err is not None
        assert err.code == "missing_tenant"

    def test_validation_error_to_dict(self):
        err = ValidationError(status=400, code="test", message="oops")
        d = err.to_dict()
        assert d["error"]["code"] == "test"
