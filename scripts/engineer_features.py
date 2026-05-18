#!/usr/bin/env python3
"""Feature engineering pipeline for real fraud datasets.

Maps raw transaction features (e.g., creditcard.csv V1-V28, Amount) to the
Deus Oculus 7-feature schema used by the AI advisory system.

The mapping uses anomaly detection and pattern analysis to compute:
- deterministic_score: Weighted anomaly score from transaction features
- typology_count: Number of fraud pattern categories detected
- rule_signal_count: Number of individual rules evaluated
- triggered_rule_count: Number of rules that triggered
- max_typology_score: Highest confidence in any fraud category
- avg_typology_score: Average confidence across fraud categories
- triggered_ratio: triggered_rule_count / rule_signal_count

Usage:
    python scripts/engineer_features.py --input datasets/creditcard.csv --output datasets/engineered.csv
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Rule definitions based on V-feature anomaly patterns
# These rules are derived from known fraud detection patterns in credit card data
RULES = [
    {"name": "v1-anomaly", "feature": "V1", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.15},
    {"name": "v2-anomaly", "feature": "V2", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.12},
    {"name": "v3-anomaly", "feature": "V3", "threshold_low": -4.0, "threshold_high": 4.0, "weight": 0.18},
    {"name": "v4-anomaly", "feature": "V4", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.10},
    {"name": "v5-anomaly", "feature": "V5", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.08},
    {"name": "v6-anomaly", "feature": "V6", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.07},
    {"name": "v7-anomaly", "feature": "V7", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.06},
    {"name": "v8-anomaly", "feature": "V8", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.05},
    {"name": "v9-anomaly", "feature": "V9", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.04},
    {"name": "v10-anomaly", "feature": "V10", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.03},
    {"name": "v11-anomaly", "feature": "V11", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.02},
    {"name": "v12-anomaly", "feature": "V12", "threshold_low": -3.0, "threshold_high": 3.0, "weight": 0.02},
    {"name": "amount-anomaly", "feature": "Amount", "threshold_low": 0, "threshold_high": 500, "weight": 0.20},
]

# Typology definitions based on V-feature clusters
TYPOLOGIES = [
    {"name": "velocity-pattern", "features": ["V1", "V2", "V3"], "weight": 0.30},
    {"name": "amount-pattern", "features": ["Amount"], "weight": 0.25},
    {"name": "time-pattern", "features": ["V4", "V5", "V6"], "weight": 0.20},
    {"name": "behavioral-pattern", "features": ["V7", "V8", "V9"], "weight": 0.15},
    {"name": "network-pattern", "features": ["V10", "V11", "V12"], "weight": 0.10},
]


def compute_deterministic_score(row: pd.Series) -> float:
    """Compute deterministic score from rule signals.
    
    Score = weighted average of triggered signals.
    Untriggered rules contribute 0.0, triggered rules contribute their weight.
    """
    total_weight = sum(rule["weight"] for rule in RULES)
    if total_weight == 0:
        return 0.0
    
    triggered_weight = 0.0
    for rule in RULES:
        value = row[rule["feature"]]
        if value < rule["threshold_low"] or value > rule["threshold_high"]:
            triggered_weight += rule["weight"]
    
    return min(1.0, triggered_weight / total_weight)


def compute_rule_signals(row: pd.Series) -> tuple[int, int, list[dict[str, Any]]]:
    """Compute rule signals from transaction features.
    
    Returns:
        (rule_signal_count, triggered_rule_count, signals)
    """
    signals = []
    triggered_count = 0
    
    for rule in RULES:
        value = row[rule["feature"]]
        triggered = value < rule["threshold_low"] or value > rule["threshold_high"]
        if triggered:
            triggered_count += 1
        signals.append({
            "ruleId": rule["name"],
            "triggered": triggered,
            "weight": rule["weight"],
        })
    
    return len(signals), triggered_count, signals


def compute_typology_scores(row: pd.Series) -> tuple[int, float, float, list[dict[str, Any]]]:
    """Compute typology scores from transaction features.
    
    Returns:
        (typology_count, max_score, avg_score, typologies)
    """
    typologies = []
    
    for typo in TYPOLOGIES:
        # Compute anomaly score for this typology
        scores = []
        for feature in typo["features"]:
            value = row[feature]
            # Normalize to 0-1 range using sigmoid-like function
            score = 1.0 / (1.0 + np.exp(-abs(value) / 2.0))
            scores.append(score)
        
        avg_score = np.mean(scores) if scores else 0.0
        typologies.append({
            "name": typo["name"],
            "score": round(avg_score, 4),
        })
    
    typo_scores = [t["score"] for t in typologies]
    max_score = max(typo_scores) if typo_scores else 0.0
    avg_score = np.mean(typo_scores) if typo_scores else 0.0
    
    return len(typologies), max_score, avg_score, typologies


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """Engineer the 7-feature schema from raw transaction data."""
    logger.info("Engineering features for %d transactions...", len(df))
    
    # Pre-compute all features in vectorized form where possible
    deterministic_scores = []
    rule_signal_counts = []
    triggered_rule_counts = []
    typology_counts = []
    max_typology_scores = []
    avg_typology_scores = []
    
    for idx, row in df.iterrows():
        det_score = compute_deterministic_score(row)
        deterministic_scores.append(det_score)
        
        rule_count, triggered_count, _ = compute_rule_signals(row)
        rule_signal_counts.append(rule_count)
        triggered_rule_counts.append(triggered_count)
        
        typo_count, max_typo, avg_typo, _ = compute_typology_scores(row)
        typology_counts.append(typo_count)
        max_typology_scores.append(max_typo)
        avg_typology_scores.append(avg_typo)
        
        if (idx + 1) % 50000 == 0:
            logger.info("Processed %d / %d transactions...", idx + 1, len(df))
    
    # Compute triggered ratio
    triggered_ratios = []
    for rule_count, triggered_count in zip(rule_signal_counts, triggered_rule_counts):
        if rule_count > 0:
            triggered_ratios.append(triggered_count / rule_count)
        else:
            triggered_ratios.append(0.0)
    
    # Add engineered features to dataframe
    df["deterministic_score"] = deterministic_scores
    df["typology_count"] = typology_counts
    df["rule_signal_count"] = rule_signal_counts
    df["triggered_rule_count"] = triggered_rule_counts
    df["max_typology_score"] = max_typology_scores
    df["avg_typology_score"] = avg_typology_scores
    df["triggered_ratio"] = triggered_ratios
    
    logger.info("Feature engineering complete.")
    return df


def load_and_engineer(input_path: Path, output_path: Path) -> pd.DataFrame:
    """Load raw transaction data, engineer features, and save."""
    logger.info("Loading data from %s...", input_path)
    df = pd.read_csv(input_path)
    logger.info("Loaded %d rows with columns: %s", len(df), list(df.columns))
    
    # Engineer features
    df = engineer_features(df)
    
    # Save engineered data
    logger.info("Saving engineered data to %s...", output_path)
    df.to_csv(output_path, index=False)
    logger.info("Saved %d rows with engineered features.", len(df))
    
    return df


def main():
    parser = argparse.ArgumentParser(description="Engineer features from real fraud datasets")
    parser.add_argument("--input", type=Path, required=True, help="Input CSV file path")
    parser.add_argument("--output", type=Path, required=True, help="Output CSV file path")
    args = parser.parse_args()
    
    if not args.input.exists():
        logger.error("Input file not found: %s", args.input)
        return 1
    
    load_and_engineer(args.input, args.output)
    return 0


if __name__ == "__main__":
    main()
