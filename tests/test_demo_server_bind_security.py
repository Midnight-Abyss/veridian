"""Security boundary tests for the unauthenticated in-memory demo server."""
from __future__ import annotations

import io
from types import SimpleNamespace

import pytest

from veridian.server_app import build_server


def test_demo_server_defaults_to_loopback_only() -> None:
    server, _state, _seed = build_server(port=0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


@pytest.mark.parametrize("host", ["0.0.0.0", "192.0.2.10", "localhost", "::"])
def test_demo_server_rejects_non_loopback_or_ambiguous_bind_hosts(host: str) -> None:
    with pytest.raises(ValueError, match="loopback IP"):
        build_server(host=host, port=0)


@pytest.mark.parametrize("content_length", ["-1", "1.5", "65537", "1000000"])
def test_demo_server_rejects_invalid_or_oversized_content_length(content_length: str) -> None:
    from veridian.server_app import _read_json_body

    handler = SimpleNamespace(
        headers={"Content-Length": content_length},
        rfile=io.BytesIO(b'{"pin":"1234"}'),
        close_connection=False,
    )
    assert _read_json_body(handler) is None
    assert handler.close_connection is True
    assert handler.rfile.tell() == 0


def test_demo_server_reads_bounded_json_object() -> None:
    from veridian.server_app import _read_json_body

    payload = b'{"customer_id":"alice-001"}'
    handler = SimpleNamespace(
        headers={"Content-Length": str(len(payload))},
        rfile=io.BytesIO(payload),
        close_connection=False,
    )
    assert _read_json_body(handler) == {"customer_id": "alice-001"}
    assert handler.close_connection is False


def test_demo_server_rejects_truncated_request_body() -> None:
    from veridian.server_app import _read_json_body

    handler = SimpleNamespace(
        headers={"Content-Length": "12"},
        rfile=io.BytesIO(b'{"x":1}'),
        close_connection=False,
    )
    assert _read_json_body(handler) is None
    assert handler.close_connection is True
