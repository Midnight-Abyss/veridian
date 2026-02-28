#!/usr/bin/env python3
"""Lightweight repository validation for docs/contracts scaffolding."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "contracts" / "decision-envelope.schema.json"
EXAMPLE_PATH = ROOT / "examples" / "decision-envelope.example.json"
SKIP_DIRS = {".git", ".pytest_cache", "__pycache__", ".venv", "venv"}


class SchemaValidationError(ValueError):
    pass


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def fail(msg: str) -> None:
    print(f"FAIL: {msg}")
    raise SystemExit(1)


def _is_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    return True


def validate_against_schema(schema: dict[str, Any], value: Any, path: str = "$") -> None:
    schema_type = schema.get("type")
    if isinstance(schema_type, str) and not _is_type(value, schema_type):
        raise SchemaValidationError(f"{path}: expected {schema_type}")

    if "enum" in schema and value not in schema["enum"]:
        raise SchemaValidationError(f"{path}: value {value!r} not in enum {schema['enum']!r}")

    if isinstance(value, str):
        min_length = schema.get("minLength")
        if isinstance(min_length, int) and len(value) < min_length:
            raise SchemaValidationError(f"{path}: string length < {min_length}")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            raise SchemaValidationError(f"{path}: value < minimum {minimum}")
        if isinstance(maximum, (int, float)) and value > maximum:
            raise SchemaValidationError(f"{path}: value > maximum {maximum}")

    if isinstance(value, list):
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if isinstance(min_items, int) and len(value) < min_items:
            raise SchemaValidationError(f"{path}: array length < {min_items}")
        if isinstance(max_items, int) and len(value) > max_items:
            raise SchemaValidationError(f"{path}: array length > {max_items}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                validate_against_schema(item_schema, item, f"{path}[{idx}]")

    if isinstance(value, dict):
        required = schema.get("required", [])
        for field in required:
            if field not in value:
                raise SchemaValidationError(f"{path}: missing required field {field!r}")

        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in properties:
                    raise SchemaValidationError(f"{path}: additional property not allowed: {key!r}")

        for key, sub_schema in properties.items():
            if key in value and isinstance(sub_schema, dict):
                validate_against_schema(sub_schema, value[key], f"{path}.{key}")


def validate_example_shape(schema: dict, example: dict) -> None:
    try:
        validate_against_schema(schema, example)
    except SchemaValidationError as exc:
        fail(f"example does not satisfy schema: {exc}")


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


def _contains_merge_conflict_markers(text: str) -> bool:
    markers = ("<" * 7 + " ", "=" * 7, ">" * 7 + " ")
    return any(marker in text for marker in markers)


def validate_no_merge_conflict_markers() -> None:
    scan_patterns = ("*.py", "*.md", "*.yml", "*.yaml", "*.toml", "*.json", "*.sh", "*.cmd", "*.ps1")
    for pattern in scan_patterns:
        for file_path in ROOT.rglob(pattern):
            if any(part in SKIP_DIRS for part in file_path.parts):
                continue
            try:
                text = file_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if _contains_merge_conflict_markers(text):
                fail(f"merge conflict markers found in: {file_path}")


def main() -> int:
    schema = load_json(SCHEMA_PATH)
    example = load_json(EXAMPLE_PATH)

    validate_example_shape(schema, example)
    validate_k8s_manifests()
    validate_docs_presence()
    validate_platform_artifacts()
    validate_no_merge_conflict_markers()

    print("PASS: repository scaffolding validation checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
