"""CLI for evaluating a decision envelope JSON file."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .engine import evaluate_transaction


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evaluate a Deus Oculus decision envelope")
    parser.add_argument("input", type=Path, help="Path to decision envelope JSON")
    parser.add_argument(
        "--ai-enforcement",
        action="store_true",
        help="Allow policy-gated AI score influence on final decision",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    payload = json.loads(args.input.read_text(encoding="utf-8"))
    result = evaluate_transaction(payload, ai_enforcement=args.ai_enforcement)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
