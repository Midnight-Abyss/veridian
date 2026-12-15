"""Security boundary tests for the unauthenticated in-memory demo server."""
from __future__ import annotations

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
