"""Audit boundary for evidence canonicalization and external anchoring."""

from __future__ import annotations

import hashlib
import json
from typing import Any


class AuditGateway:
    """Produces canonical integrity hash for decision artifacts."""

    def create_artifact_hash(self, artifact: dict[str, Any]) -> str:
        encoded = json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
