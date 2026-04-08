"""Audit boundary for evidence canonicalization and external anchoring."""

from __future__ import annotations

import hashlib
import json
import logging
from abc import ABC, abstractmethod
from typing import Any

logger = logging.getLogger(__name__)


class BlockchainProvider(ABC):
    """Abstract interface for blockchain anchoring."""

    @abstractmethod
    def anchor_hash(self, artifact_hash: str) -> str:
        """Submit the hash to an immutable ledger and return the chain reference.
        
        If offline or unavailable, return an empty string or local mock reference.
        """


class MockBlockchainProvider(BlockchainProvider):
    """Mock implementation for testing and development."""

    def anchor_hash(self, artifact_hash: str) -> str:
        logger.info(f"Mock anchoring hash to blockchain: {artifact_hash}")
        # Return a mock transaction hash or chain reference
        return f"mock-tx-{artifact_hash[:12]}"


class AuditGateway:
    """Produces canonical integrity hash for decision artifacts and anchors them."""

    def __init__(self, provider: BlockchainProvider | None = None) -> None:
        self.provider = provider or MockBlockchainProvider()

    def create_artifact_hash(self, artifact: dict[str, Any]) -> str:
        """Canonicalize and hash the artifact."""
        encoded = json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def anchor_decision(self, artifact: dict[str, Any]) -> dict[str, str]:
        """Create a hash and optionally anchor to an external ledger."""
        artifact_hash = self.create_artifact_hash(artifact)
        
        try:
            chain_ref = self.provider.anchor_hash(artifact_hash)
        except Exception as e:
            logger.error(f"Failed to anchor hash to blockchain: {e}")
            chain_ref = ""

        return {
            "artifact_hash": artifact_hash,
            "chain_ref": chain_ref,
        }
