"""Tests for the CORS middleware."""

from __future__ import annotations

from io import BytesIO
from http.server import BaseHTTPRequestHandler
from unittest.mock import MagicMock

from deus_oculus.middleware import (
    CORSConfig,
    apply_cors_headers,
    handle_cors_preflight,
)


def _mock_handler(origin: str | None = None) -> MagicMock:
    handler = MagicMock(spec=BaseHTTPRequestHandler)
    handler.headers = {"Origin": origin} if origin else {}
    return handler


class TestCORSConfig:
    def test_defaults_disabled(self):
        config = CORSConfig()
        assert config.enabled is False

    def test_custom_origins(self):
        config = CORSConfig(enabled=True, allowed_origins=("https://example.com",))
        assert "https://example.com" in config.allowed_origins


class TestApplyCORSHeaders:
    def test_disabled_adds_no_headers(self):
        handler = _mock_handler()
        cors = CORSConfig(enabled=False)
        apply_cors_headers(handler, cors, origin="https://example.com")
        handler.send_header.assert_not_called()

    def test_wildcard_origin(self):
        handler = _mock_handler()
        cors = CORSConfig(enabled=True, allowed_origins=("*",))
        apply_cors_headers(handler, cors, origin="https://example.com")
        handler.send_header.assert_any_call("Access-Control-Allow-Origin", "*")

    def test_specific_origin_match(self):
        handler = _mock_handler()
        cors = CORSConfig(enabled=True, allowed_origins=("https://app.example.com",))
        apply_cors_headers(handler, cors, origin="https://app.example.com")
        handler.send_header.assert_any_call("Access-Control-Allow-Origin", "https://app.example.com")
        handler.send_header.assert_any_call("Vary", "Origin")

    def test_origin_mismatch_no_headers(self):
        handler = _mock_handler()
        cors = CORSConfig(enabled=True, allowed_origins=("https://trusted.com",))
        apply_cors_headers(handler, cors, origin="https://evil.com")
        # Should not have set Allow-Origin
        origin_calls = [
            call for call in handler.send_header.call_args_list
            if call[0][0] == "Access-Control-Allow-Origin"
        ]
        assert len(origin_calls) == 0

    def test_credentials_header(self):
        handler = _mock_handler()
        cors = CORSConfig(enabled=True, allow_credentials=True)
        apply_cors_headers(handler, cors, origin="https://example.com")
        handler.send_header.assert_any_call("Access-Control-Allow-Credentials", "true")


class TestHandleCorsPreflight:
    def test_disabled_returns_false(self):
        handler = _mock_handler()
        cors = CORSConfig(enabled=False)
        assert handle_cors_preflight(handler, cors) is False

    def test_enabled_returns_true(self):
        handler = _mock_handler(origin="https://example.com")
        cors = CORSConfig(enabled=True)
        assert handle_cors_preflight(handler, cors) is True
        handler.send_response.assert_called_with(204)
