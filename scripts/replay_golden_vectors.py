#!/usr/bin/env python3
"""Replay deterministic golden vectors against the decision engine."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from json import JSONDecodeError

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from deus_oculus.engine import evaluate_transaction


class GoldenVectorError(ValueError):
    """Raised when golden vectors are malformed or replay assertions fail."""


def _load_vectors(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise GoldenVectorError(f"golden vector file not found: {path}") from exc

    try:
        data = json.loads(text)
    except JSONDecodeError as exc:
        raise GoldenVectorError(f"golden vector file is not valid JSON: {path}") from exc

    if not isinstance(data, list) or not data:
        raise GoldenVectorError("golden vector file must be a non-empty JSON array")
    return data


def _validate_vector_shape(vector: dict, idx: int) -> None:
    for key in ("name", "input", "expected"):
        if key not in vector:
            raise GoldenVectorError(f"vector[{idx}] missing required key: {key}")

    if not isinstance(vector["name"], str) or not vector["name"].strip():
        raise GoldenVectorError(f"vector[{idx}].name must be a non-empty string")

    if "ai_enforcement" in vector and not isinstance(vector["ai_enforcement"], bool):
        raise GoldenVectorError(f"vector[{idx}].ai_enforcement must be a boolean when provided")

    if not isinstance(vector["input"], dict):
        raise GoldenVectorError(f"vector[{idx}].input must be an object")
    if not isinstance(vector["expected"], dict):
        raise GoldenVectorError(f"vector[{idx}].expected must be an object")

    expected = vector["expected"]
    for expected_key in ("deterministicDecision", "finalDecision"):
        if expected_key not in expected:
            raise GoldenVectorError(f"vector[{idx}].expected missing required key: {expected_key}")
        if not isinstance(expected[expected_key], str) or not expected[expected_key].strip():
            raise GoldenVectorError(f"vector[{idx}].expected.{expected_key} must be a non-empty string")

    if "artifactHash" in expected and expected["artifactHash"] is not None and not isinstance(expected["artifactHash"], str):
        raise GoldenVectorError(f"vector[{idx}].expected.artifactHash must be a string or null")


def replay_vectors(vectors: list[dict]) -> list[str]:
    failures: list[str] = []
    seen_names: set[str] = set()
    for idx, vector in enumerate(vectors):
        _validate_vector_shape(vector, idx)
        name = vector["name"]
        if name in seen_names:
            raise GoldenVectorError(f"duplicate vector name: {name!r}")
        seen_names.add(name)

        ai_enforcement = bool(vector.get("ai_enforcement", False))
        actual = evaluate_transaction(vector["input"], ai_enforcement=ai_enforcement)
        expected = vector["expected"]

        expected_det = expected.get("deterministicDecision")
        expected_final = expected.get("finalDecision")
        expected_hash = expected.get("artifactHash")

        if actual.get("deterministicDecision") != expected_det:
            failures.append(
                f"{name}: deterministicDecision expected={expected_det!r} actual={actual.get('deterministicDecision')!r}"
            )
        if actual.get("finalDecision") != expected_final:
            failures.append(f"{name}: finalDecision expected={expected_final!r} actual={actual.get('finalDecision')!r}")
        actual_hash = ((actual.get("audit") or {}).get("artifactHash"))
        if expected_hash is not None and actual_hash != expected_hash:
            failures.append(f"{name}: artifactHash expected={expected_hash!r} actual={actual_hash!r}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Replay deterministic golden vectors")
    parser.add_argument(
        "--vectors",
        default="tests/golden/decision_replay_vectors.json",
        help="Path to golden replay vectors JSON",
    )
    args = parser.parse_args()

    try:
        vectors = _load_vectors(Path(args.vectors))
        failures = replay_vectors(vectors)
    except GoldenVectorError as exc:
        print("GOLDEN_REPLAY_INVALID")
        print(f"- {exc}")
        return 2
    if failures:
        print("GOLDEN_REPLAY_FAIL")
        for msg in failures:
            print(f"- {msg}")
        return 1

    print(f"GOLDEN_REPLAY_PASS ({len(vectors)} vectors)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
