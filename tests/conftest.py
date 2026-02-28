"""Pytest bootstrap for local import resolution.

Ensures tests can import:
- package modules from ``src/deus_oculus``
- helper modules from repository-root folders like ``scripts``
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

for candidate in (str(ROOT), str(SRC)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)
