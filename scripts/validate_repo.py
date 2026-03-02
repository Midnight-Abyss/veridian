#!/usr/bin/env python3
"""Lightweight repository validation for docs/contracts scaffolding."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

from check_perf_budget import PerfResultValidationError, validate_result_shape

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "contracts" / "decision-envelope.schema.json"
EXAMPLE_PATH = ROOT / "examples" / "decision-envelope.example.json"
PERF_WORKFLOW_PATH = ROOT / ".github" / "workflows" / "perf-budget.yml"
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



def validate_perf_baselines() -> None:
    baselines = [
        ROOT / ".ci" / "perf-baselines" / "smoke.json",
        ROOT / ".ci" / "perf-baselines" / "burst.json",
    ]
    for baseline_path in baselines:
        if not baseline_path.exists():
            fail(f"missing perf baseline: {baseline_path}")
        try:
            baseline = load_json(baseline_path)
            validate_result_shape(baseline)
        except (json.JSONDecodeError, PerfResultValidationError, ValueError) as exc:
            fail(f"invalid perf baseline {baseline_path}: {exc}")


def validate_perf_baseline_profile_metadata() -> None:
    expected = {
        "smoke": {
            "requests": 120,
            "concurrency": 8,
            "timeout_s": 10,
            "retries": 1,
            "retry_backoff_ms": 50,
        },
        "burst": {
            "requests": 240,
            "concurrency": 16,
            "timeout_s": 10,
            "retries": 1,
            "retry_backoff_ms": 50,
        },
    }

    for profile, expected_fields in expected.items():
        baseline_path = ROOT / ".ci" / "perf-baselines" / f"{profile}.json"
        baseline = load_json(baseline_path)
        for key, expected_value in expected_fields.items():
            actual = baseline.get(key)
            if actual != expected_value:
                fail(
                    f"perf baseline {profile} expected {key}={expected_value!r}, got {actual!r}"
                )


def _extract_profile_block(workflow_text: str, profile: str) -> str:
    marker = f"- name: {profile}"
    idx = workflow_text.find(marker)
    if idx < 0:
        return ""
    rest = workflow_text[idx:]
    next_idx = rest.find("\n          - name: ", 1)
    if next_idx < 0:
        return rest
    return rest[:next_idx]


def validate_perf_workflow_profile_metadata() -> None:
    if not PERF_WORKFLOW_PATH.exists():
        fail(f"missing perf workflow: {PERF_WORKFLOW_PATH}")

    try:
        workflow_text = PERF_WORKFLOW_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        fail(f"unable to read perf workflow {PERF_WORKFLOW_PATH}: {exc}")

    expected_snippets = {
        "smoke": [
            "requests: 120",
            "concurrency: 8",
            "timeout_s: 10",
            "baseline: .ci/perf-baselines/smoke.json",
            "max_p95_regression_pct: 30",
            "max_rps_drop_pct: 25",
        ],
        "burst": [
            "requests: 240",
            "concurrency: 16",
            "timeout_s: 10",
            "baseline: .ci/perf-baselines/burst.json",
            "max_p95_regression_pct: 35",
            "max_rps_drop_pct: 30",
        ],
    }

    for profile, snippets in expected_snippets.items():
        marker = f"- name: {profile}"
        marker_count = workflow_text.count(marker)
        if marker_count != 1:
            fail(f"perf workflow expected exactly one {profile} profile block, found {marker_count}")

        block = _extract_profile_block(workflow_text, profile)
        if not block:
            fail(f"perf workflow missing profile block: {profile}")
        for snippet in snippets:
            if snippet not in block:
                fail(f"perf workflow missing {profile} snippet: {snippet}")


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
    validate_perf_baselines()
    validate_perf_baseline_profile_metadata()
    validate_perf_workflow_profile_metadata()
    validate_no_merge_conflict_markers()

    print("PASS: repository scaffolding validation checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
