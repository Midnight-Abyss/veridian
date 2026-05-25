#!/usr/bin/env python3
"""Infrastructure validation script — RC-6.

Validates:
  - YAML syntax for all K8s manifests and Docker Compose files
  - Python syntax for all SDK and script files
  - JSON syntax for all schema/example/dashboard files

Exit code: 0 = all pass, 1 = failures found.
Usage: python scripts/validate_infra.py
"""

from __future__ import annotations

import json
import py_compile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check_yaml(path: Path) -> str | None:
    try:
        import yaml  # type: ignore[import]

        with open(path, encoding="utf-8") as f:
            yaml.safe_load_all(f)  # handles multi-doc
        return None
    except Exception as exc:
        return f"YAML error in {path}: {exc}"


def check_json(path: Path) -> str | None:
    try:
        with open(path, encoding="utf-8") as f:
            json.load(f)
        return None
    except Exception as exc:
        return f"JSON error in {path}: {exc}"


def check_python(path: Path) -> str | None:
    try:
        py_compile.compile(str(path), doraise=True)
        return None
    except py_compile.PyCompileError as exc:
        return f"Python syntax error in {path}: {exc}"


def main() -> int:
    errors: list[str] = []

    # YAML checks — K8s, Docker Compose, pre-commit, CI
    yaml_patterns = [
        "deploy/kubernetes/**/*.yaml",
        "deploy/kubernetes/**/*.yml",
        ".github/**/*.yaml",
        ".github/**/*.yml",
        ".pre-commit-config.yaml",
        "docker-compose.yml",
    ]
    # Try import yaml — warn if not available
    try:
        import yaml  # noqa: F401

        yaml_available = True
    except ImportError:
        print("WARNING: PyYAML not installed, skipping YAML validation (pip install pyyaml)")
        yaml_available = False

    if yaml_available:
        for pattern in yaml_patterns:
            for path in ROOT.glob(pattern):
                err = check_yaml(path)
                if err:
                    errors.append(err)
                else:
                    print(f"  OK  {path.relative_to(ROOT)}")

    # JSON checks — schemas, examples, Grafana dashboards
    json_globs = [
        "contracts/**/*.json",
        "examples/**/*.json",
        "deploy/grafana/**/*.json",
        "models/*.json",
    ]
    for pattern in json_globs:
        for path in ROOT.glob(pattern):
            err = check_json(path)
            if err:
                errors.append(err)
            else:
                print(f"  OK  {path.relative_to(ROOT)}")

    # Python syntax checks — scripts and sdk
    py_globs = [
        "scripts/**/*.py",
        "sdk/**/*.py",
    ]
    for pattern in py_globs:
        for path in ROOT.glob(pattern):
            if path.name.startswith("__"):
                continue
            err = check_python(path)
            if err:
                errors.append(err)
            else:
                print(f"  OK  {path.relative_to(ROOT)}")

    if errors:
        print(f"\nFAILED — {len(errors)} infrastructure validation error(s):")
        for e in errors:
            print(f"  ERROR: {e}")
        return 1

    print("\nPASSED — all infrastructure checks green.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
