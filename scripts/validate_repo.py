#!/usr/bin/env python3
"""Lightweight repository validation for docs/contracts scaffolding."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "contracts" / "decision-envelope.schema.json"
EXAMPLE_PATH = ROOT / "examples" / "decision-envelope.example.json"


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def fail(msg: str) -> None:
    print(f"FAIL: {msg}")
    raise SystemExit(1)


def validate_example_shape(schema: dict, example: dict) -> None:
    required = schema.get("required", [])
    for field in required:
        if field not in example:
            fail(f"example missing required field: {field}")

    if example["deterministicDecision"] not in {"allow", "review", "block"}:
        fail("deterministicDecision has invalid value")

    score = example["deterministicScore"]
    if not isinstance(score, (int, float)) or not (0 <= score <= 1):
        fail("deterministicScore out of range [0,1]")

    if not isinstance(example["typologies"], list) or not example["typologies"]:
        fail("typologies must be a non-empty array")

    if not isinstance(example["ruleSignals"], list) or not example["ruleSignals"]:
        fail("ruleSignals must be a non-empty array")


def validate_k8s_manifests() -> None:
    base = ROOT / "deploy" / "kubernetes" / "base"
    files = sorted(base.glob("*.yaml"))
    if not files:
        fail("no Kubernetes base manifests found")

    for manifest in files:
        text = manifest.read_text(encoding="utf-8")
        if "apiVersion:" not in text or "kind:" not in text:
            fail(f"manifest missing apiVersion/kind: {manifest}")


def validate_docs_presence() -> None:
    required_docs = [
        ROOT / "docs" / "architecture" / "target-architecture.md",
        ROOT / "docs" / "implementation-roadmap.md",
        ROOT / "docs" / "adr" / "0001-core-decision-authority.md",
        ROOT / "docs" / "adr" / "0002-ai-advisory-rollout.md",
        ROOT / "docs" / "adr" / "0003-blockchain-audit-hashing.md",
    ]
    for p in required_docs:
        if not p.exists():
            fail(f"required documentation missing: {p}")




def validate_platform_artifacts() -> None:
    required = [
        ROOT / "Dockerfile",
        ROOT / "docker-compose.yml",
        ROOT / "scripts" / "run-api.sh",
        ROOT / "scripts" / "run-api.cmd",
        ROOT / "scripts" / "run-api.ps1",
        ROOT / "docs" / "platform" / "platform-independence.md",
        ROOT / "docs" / "api" / "openapi.json",
        ROOT / "docs" / "data-layer.md",
    ]
    for p in required:
        if not p.exists():
            fail(f"missing platform artifact: {p}")

def main() -> int:
    schema = load_json(SCHEMA_PATH)
    example = load_json(EXAMPLE_PATH)

    validate_example_shape(schema, example)
    validate_k8s_manifests()
    validate_docs_presence()
    validate_platform_artifacts()

    print("PASS: repository scaffolding validation checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
