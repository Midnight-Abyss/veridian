"""Offline Simulation and Backtesting Engine.

Allows data science teams to replay millions of raw historical transactions
against the *current* code / rule thresholds without actually dropping
network traffic or affecting live production rate-limiters.

Useful for deriving True Positive / False Positive drift matrixes.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from .engine import evaluate_with_rules

logger = logging.getLogger(__name__)


class BacktestEngine:
    """Replays historical payloads against the live deterministic engine."""

    def __init__(self, repo: Any = None):
        self.repo = repo

    def replay_file(self, file_path: str) -> dict[str, Any]:
        """Replay a JSONL file of historical raw transactions.
        
        Expected JSON format per line:
        { "expected_decision": "allow", "request": { ...DecisionEnvelope... } }
        """
        results = {
            "total": 0,
            "matched": 0,
            "mismatched": 0,
            "true_positives": 0,    # Blocked and expected block
            "false_positives": 0,   # Blocked but expected allow
            "true_negatives": 0,    # Allowed and expected allow
            "false_negatives": 0,   # Allowed but expected block
            "latency_ms_avg": 0.0,
        }

        total_latency = 0.0

        try:
            with open(file_path, "r") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(line)
                        expected = record.get("expected_decision", "allow")
                        req_data = record.get("request", {})
                                                
                        start = time.monotonic()
                        # Use functional evaluate_with_rules which expects dictionary envelope
                        resp = evaluate_with_rules(req_data)
                        total_latency += (time.monotonic() - start) * 1000
                        
                        results["total"] += 1
                        
                        decision = resp.get("deterministicDecision", "allow")
                        
                        if decision == expected:
                            results["matched"] += 1
                            if expected == "block":
                                results["true_positives"] += 1
                            else:
                                results["true_negatives"] += 1
                        else:
                            results["mismatched"] += 1
                            if decision == "block" and expected != "block":
                                results["false_positives"] += 1
                            elif decision != "block" and expected == "block":
                                results["false_negatives"] += 1
                                
                    except Exception as e:
                        logger.warning(f"Failed to replay record: {e}")
                        
        except FileNotFoundError:
            logger.error(f"Backtest file not found: {file_path}")
            return results

        if results["total"] > 0:
            results["latency_ms_avg"] = round(total_latency / results["total"], 2)

        return results
