"""Data Lake exporter for offline data intelligence.

Exports evaluation snapshots into columnar formats (Parquet) or JSONL
for mass ingestion into Snowflake, BigQuery, or AWS Athena.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

logger = logging.getLogger(__name__)


class DataLakeExporter:
    """Handles archival of evaluation records."""

    def __init__(self, output_dir: str = "./data/lake"):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)
        self._current_date = time.strftime("%Y-%m-%d", time.gmtime())
        self._buffer: list[dict[str, Any]] = []
        self._buffer_size = 100

    def _get_filename(self, extension: str) -> str:
        return os.path.join(self.output_dir, f"decisions_{self._current_date}.{extension}")

    def archive(self, response: dict[str, Any]) -> None:
        """Add a decision to the archival buffer."""
        record = {
            "transaction_id": response.get("transactionId", "unknown"),
            "tenant_id": "unknown",  # Extracted from context in production hook
            "decision": response.get("ai", {}).get("suggestedDecision") or response.get("deterministicDecision", "allow"),
            "deterministic_score": response.get("deterministicScore", 0.0),
            "score": response.get("ai", {}).get("riskScore", response.get("deterministicScore", 0.0)),
            "timestamp": time.time(),
            "integrity_hash": response.get("audit", {}).get("artifactHash", ""),
            "triggered_rules": [r.get("ruleId") for r in response.get("ruleAnalysis", {}).get("ruleResults", []) if r.get("triggered")],
        }
        self._buffer.append(record)

        if len(self._buffer) >= self._buffer_size:
            self.flush()

    def flush(self) -> None:
        """Write the buffer to disk."""
        if not self._buffer:
            return

        # Always write JSONL as a universal backup
        try:
            jsonl_path = self._get_filename("jsonl")
            with open(jsonl_path, "a") as f:
                for record in self._buffer:
                    f.write(json.dumps(record) + "\n")
        except Exception as e:
            logger.error(f"Failed to write to data lake: {e}")

        # Attempt to write Parquet if pyarrow/pandas is installed
        try:
            import pandas as pd

            parquet_path = self._get_filename("parquet")
            df = pd.DataFrame(self._buffer)
            # Append if exists, otherwise write new
            if os.path.exists(parquet_path):
                existing_df = pd.read_parquet(parquet_path)
                df = pd.concat([existing_df, df], ignore_index=True)
            df.to_parquet(parquet_path, engine="pyarrow")
        except ImportError:
            pass  # Fallback to pure JSONL if analytical libraries are missing

        self._buffer.clear()
