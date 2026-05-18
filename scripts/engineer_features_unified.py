#!/usr/bin/env python3
"""Unified feature engineering pipeline for multiple real fraud datasets.

Processes each dataset separately based on its format, then combines
the engineered features into a single training dataset.

Supports:
- creditcard.csv format (V1-V28, Amount, Class)
- credit-card-fraud format (amt, category, lat/long, is_fraud, etc.)

Maps raw transaction features to the Deus Oculus 7-feature schema:
- deterministic_score
- typology_count
- rule_signal_count
- triggered_rule_count
- max_typology_score
- avg_typology_score
- triggered_ratio

Usage:
    python scripts/engineer_features_unified.py --input datasets/ --output datasets/engineered_combined.csv
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

import numpy as np
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Rules for creditcard.csv format (V1-V28, Amount)
CREDITCARD_RULES = [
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

# Rules for transaction format (amt, category, lat/long, etc.)
TRANSACTION_RULES = [
    {"name": "amount-anomaly", "feature": "amt", "threshold_low": 0, "threshold_high": 500, "weight": 0.25},
    {"name": "high-amount", "feature": "amt", "threshold_low": 0, "threshold_high": 1000, "weight": 0.20},
    {"name": "location-anomaly", "feature": "merch_lat", "threshold_low": 20.0, "threshold_high": 50.0, "weight": 0.15},
    {"name": "merchant-distance", "feature": "merch_long", "threshold_low": -120.0, "threshold_high": -70.0, "weight": 0.10},
    {"name": "time-anomaly", "feature": "hour", "threshold_low": 6, "threshold_high": 22, "weight": 0.10},
    {"name": "category-risk", "feature": "category_risk", "threshold_low": 0, "threshold_high": 0.5, "weight": 0.10},
    {"name": "velocity-indicator", "feature": "city_pop", "threshold_low": 1000, "threshold_high": 1000000, "weight": 0.05},
    {"name": "zip-mismatch", "feature": "zip_diff", "threshold_low": 0, "threshold_high": 100, "weight": 0.05},
]

# Rules for IEEE-CIS format (transaction_amt, card features, C/D/M features)
IEEE_CIS_RULES = [
    {"name": "amount-anomaly", "feature": "transaction_amt", "threshold_low": 0, "threshold_high": 500, "weight": 0.20},
    {"name": "high-amount", "feature": "transaction_amt", "threshold_low": 0, "threshold_high": 1000, "weight": 0.15},
    {"name": "card-risk", "feature": "card1_historical_fraud_rate", "threshold_low": 0, "threshold_high": 0.05, "weight": 0.15},
    {"name": "email-risk", "feature": "email_historical_fraud_rate", "threshold_low": 0, "threshold_high": 0.05, "weight": 0.10},
    {"name": "velocity-anomaly", "feature": "card1_txn_count", "threshold_low": 1, "threshold_high": 100, "weight": 0.10},
    {"name": "amount-ratio", "feature": "amt_vs_card_avg_ratio", "threshold_low": 0.5, "threshold_high": 2.0, "weight": 0.10},
    {"name": "time-anomaly", "feature": "hour_of_day", "threshold_low": 6, "threshold_high": 22, "weight": 0.10},
    {"name": "dist-anomaly", "feature": "dist1", "threshold_low": 0, "threshold_high": 500, "weight": 0.05},
    {"name": "product-risk", "feature": "is_high_risk_product", "threshold_low": 0, "threshold_high": 0.5, "weight": 0.05},
]

# Typology definitions
TYPOLOGIES = [
    {"name": "velocity-pattern", "weight": 0.30},
    {"name": "amount-pattern", "weight": 0.25},
    {"name": "location-pattern", "weight": 0.20},
    {"name": "behavioral-pattern", "weight": 0.15},
    {"name": "network-pattern", "weight": 0.10},
]

# Category risk scores for transaction data
CATEGORY_RISK = {
    "misc_net": 0.3, "misc_pos": 0.2, "grocery_pos": 0.05, "grocery_net": 0.1,
    "entertainment": 0.15, "travel": 0.25, "hotel": 0.2, "gas_transport": 0.1,
    "food_dining": 0.1, "shopping_net": 0.2, "shopping_pos": 0.1,
    "health_fitness": 0.05, "personal_care": 0.05, "home": 0.1,
    "kids_pets": 0.1, "clothing": 0.15, "electronics": 0.25,
}


def detect_dataset_format(df: pd.DataFrame) -> str:
    """Detect the format of the input dataset."""
    if "V1" in df.columns and "Amount" in df.columns:
        return "creditcard"
    elif "amt" in df.columns and "is_fraud" in df.columns:
        return "transaction"
    elif "transaction_amt" in df.columns and "is_fraud" in df.columns:
        return "ieee_cis"
    else:
        raise ValueError(f"Unknown dataset format. Columns: {list(df.columns)}")


def preprocess_transaction_data(df: pd.DataFrame) -> pd.DataFrame:
    """Preprocess transaction data for feature engineering."""
    logger.info("Preprocessing transaction data...")
    
    # Extract hour from transaction time
    if "trans_date_trans_time" in df.columns:
        df["trans_date_trans_time"] = pd.to_datetime(df["trans_date_trans_time"])
        df["hour"] = df["trans_date_trans_time"].dt.hour
    elif "unix_time" in df.columns:
        df["hour"] = pd.to_datetime(df["unix_time"], unit="s").dt.hour
    
    # Add category risk score
    df["category_risk"] = df["category"].map(CATEGORY_RISK).fillna(0.1)
    
    # Compute zip code difference
    if "zip" in df.columns and "merch_zipcode" in df.columns:
        df["zip"] = pd.to_numeric(df["zip"], errors="coerce").fillna(0).astype(int)
        df["merch_zipcode"] = pd.to_numeric(df["merch_zipcode"], errors="coerce").fillna(0).astype(int)
        df["zip_diff"] = abs(df["zip"] - df["merch_zipcode"])
    else:
        df["zip_diff"] = 0
    
    # Fill missing values
    df["merch_lat"] = df["merch_lat"].fillna(df["lat"])
    df["merch_long"] = df["merch_long"].fillna(df["long"])
    
    return df


def engineer_features_creditcard(df: pd.DataFrame) -> pd.DataFrame:
    """Engineer features for creditcard.csv format."""
    logger.info("Engineering features for creditcard format (%d rows)...", len(df))
    
    # Vectorized rule evaluation
    deterministic_scores = np.zeros(len(df))
    total_weight = sum(rule["weight"] for rule in CREDITCARD_RULES)
    
    for rule in CREDITCARD_RULES:
        values = df[rule["feature"]].values
        triggered = (values < rule["threshold_low"]) | (values > rule["threshold_high"])
        deterministic_scores += triggered * rule["weight"]
    
    deterministic_scores = np.minimum(1.0, deterministic_scores / total_weight)
    
    # Typology scores based on V-feature clusters
    v_features = [f"V{i}" for i in range(1, 29) if f"V{i}" in df.columns]
    v_values = df[v_features].values
    
    # Compute typology scores using PCA-like clustering
    typo_scores = np.zeros((len(df), len(TYPOLOGIES)))
    for i, typo in enumerate(TYPOLOGIES):
        # Use subsets of V features for each typology
        start_idx = (i * 5) % len(v_features)
        end_idx = min(start_idx + 5, len(v_features))
        subset = v_values[:, start_idx:end_idx]
        avg_abs = np.mean(np.abs(subset), axis=1)
        # Sigmoid normalization
        typo_scores[:, i] = 1.0 / (1.0 + np.exp(-avg_abs / 2.0))
    
    max_typology_scores = np.max(typo_scores, axis=1)
    avg_typology_scores = np.mean(typo_scores, axis=1)
    
    # Rule signals
    rule_signal_count = len(CREDITCARD_RULES)
    triggered_rule_counts = np.zeros(len(df))
    for rule in CREDITCARD_RULES:
        values = df[rule["feature"]].values
        triggered = (values < rule["threshold_low"]) | (values > rule["threshold_high"])
        triggered_rule_counts += triggered.astype(float)
    
    triggered_ratios = np.where(rule_signal_count > 0, triggered_rule_counts / rule_signal_count, 0.0)
    
    # Add features to dataframe
    df["deterministic_score"] = deterministic_scores
    df["typology_count"] = len(TYPOLOGIES)
    df["rule_signal_count"] = rule_signal_count
    df["triggered_rule_count"] = triggered_rule_counts
    df["max_typology_score"] = max_typology_scores
    df["avg_typology_score"] = avg_typology_scores
    df["triggered_ratio"] = triggered_ratios
    
    return df


def engineer_features_transaction(df: pd.DataFrame) -> pd.DataFrame:
    """Engineer features for transaction format."""
    logger.info("Engineering features for transaction format (%d rows)...", len(df))
    
    df = preprocess_transaction_data(df)
    
    # Vectorized rule evaluation
    deterministic_scores = np.zeros(len(df))
    total_weight = sum(rule["weight"] for rule in TRANSACTION_RULES)
    
    for rule in TRANSACTION_RULES:
        if rule["feature"] not in df.columns:
            continue
        values = df[rule["feature"]].values
        triggered = (values < rule["threshold_low"]) | (values > rule["threshold_high"])
        deterministic_scores += triggered * rule["weight"]
    
    deterministic_scores = np.minimum(1.0, deterministic_scores / total_weight)
    
    # Typology scores
    typo_scores = np.zeros((len(df), len(TYPOLOGIES)))
    
    # Velocity pattern: based on hour and city population
    if "hour" in df.columns:
        hour_norm = 1.0 / (1.0 + np.exp(-np.abs(df["hour"].values - 12) / 6.0))
        typo_scores[:, 0] = hour_norm
    
    # Amount pattern
    if "amt" in df.columns:
        amt_norm = 1.0 / (1.0 + np.exp(-np.abs(df["amt"].values - 100) / 200.0))
        typo_scores[:, 1] = amt_norm
    
    # Location pattern
    if "merch_lat" in df.columns and "merch_long" in df.columns:
        loc_diff = np.sqrt(
            (df["merch_lat"].values - df["lat"].values) ** 2 +
            (df["merch_long"].values - df["long"].values) ** 2
        )
        loc_norm = 1.0 / (1.0 + np.exp(-loc_diff / 0.5))
        typo_scores[:, 2] = loc_norm
    
    # Behavioral pattern: based on category risk
    if "category_risk" in df.columns:
        typo_scores[:, 3] = df["category_risk"].values
    
    # Network pattern: based on zip difference
    if "zip_diff" in df.columns:
        zip_norm = 1.0 / (1.0 + np.exp(-df["zip_diff"].values / 500.0))
        typo_scores[:, 4] = zip_norm
    
    max_typology_scores = np.max(typo_scores, axis=1)
    avg_typology_scores = np.mean(typo_scores, axis=1)
    
    # Rule signals
    rule_signal_count = len(TRANSACTION_RULES)
    triggered_rule_counts = np.zeros(len(df))
    for rule in TRANSACTION_RULES:
        if rule["feature"] not in df.columns:
            continue
        values = df[rule["feature"]].values
        triggered = (values < rule["threshold_low"]) | (values > rule["threshold_high"])
        triggered_rule_counts += triggered.astype(float)
    
    triggered_ratios = np.where(rule_signal_count > 0, triggered_rule_counts / rule_signal_count, 0.0)
    
    # Add features to dataframe
    df["deterministic_score"] = deterministic_scores
    df["typology_count"] = len(TYPOLOGIES)
    df["rule_signal_count"] = rule_signal_count
    df["triggered_rule_count"] = triggered_rule_counts
    df["max_typology_score"] = max_typology_scores
    df["avg_typology_score"] = avg_typology_scores
    df["triggered_ratio"] = triggered_ratios
    
    return df


def engineer_features_ieee_cis(df: pd.DataFrame) -> pd.DataFrame:
    """Engineer features for IEEE-CIS format."""
    logger.info("Engineering features for IEEE-CIS format (%d rows)...", len(df))
    
    # Fill missing values for numeric columns
    numeric_cols = df.select_dtypes(include=[np.number]).columns
    df[numeric_cols] = df[numeric_cols].fillna(0)
    
    # Vectorized rule evaluation
    deterministic_scores = np.zeros(len(df))
    total_weight = sum(rule["weight"] for rule in IEEE_CIS_RULES)
    
    for rule in IEEE_CIS_RULES:
        if rule["feature"] not in df.columns:
            continue
        values = pd.to_numeric(df[rule["feature"]], errors="coerce").fillna(0).values
        triggered = (values < rule["threshold_low"]) | (values > rule["threshold_high"])
        deterministic_scores += triggered * rule["weight"]
    
    deterministic_scores = np.minimum(1.0, deterministic_scores / total_weight)
    
    # Typology scores
    typo_scores = np.zeros((len(df), len(TYPOLOGIES)))
    
    # Velocity pattern: based on card transaction count
    if "card1_txn_count" in df.columns:
        txn_count = pd.to_numeric(df["card1_txn_count"], errors="coerce").fillna(0).values
        txn_norm = 1.0 / (1.0 + np.exp(-np.abs(txn_count - 10) / 20.0))
        typo_scores[:, 0] = txn_norm
    
    # Amount pattern
    if "transaction_amt" in df.columns:
        amt = pd.to_numeric(df["transaction_amt"], errors="coerce").fillna(0).values
        amt_norm = 1.0 / (1.0 + np.exp(-np.abs(amt - 100) / 200.0))
        typo_scores[:, 1] = amt_norm
    
    # Location pattern: based on distance features
    if "dist1" in df.columns:
        dist = pd.to_numeric(df["dist1"], errors="coerce").fillna(0).values
        dist_norm = 1.0 / (1.0 + np.exp(-dist / 100.0))
        typo_scores[:, 2] = dist_norm
    
    # Behavioral pattern: based on card fraud rate
    if "card1_historical_fraud_rate" in df.columns:
        fraud_rate = pd.to_numeric(df["card1_historical_fraud_rate"], errors="coerce").fillna(0).values
        typo_scores[:, 3] = fraud_rate
    
    # Network pattern: based on email fraud rate
    if "email_historical_fraud_rate" in df.columns:
        email_fraud_rate = pd.to_numeric(df["email_historical_fraud_rate"], errors="coerce").fillna(0).values
        typo_scores[:, 4] = email_fraud_rate
    
    max_typology_scores = np.max(typo_scores, axis=1)
    avg_typology_scores = np.mean(typo_scores, axis=1)
    
    # Rule signals
    rule_signal_count = len(IEEE_CIS_RULES)
    triggered_rule_counts = np.zeros(len(df))
    for rule in IEEE_CIS_RULES:
        if rule["feature"] not in df.columns:
            continue
        values = pd.to_numeric(df[rule["feature"]], errors="coerce").fillna(0).values
        triggered = (values < rule["threshold_low"]) | (values > rule["threshold_high"])
        triggered_rule_counts += triggered.astype(float)
    
    triggered_ratios = np.where(rule_signal_count > 0, triggered_rule_counts / rule_signal_count, 0.0)
    
    # Add features to dataframe
    df["deterministic_score"] = deterministic_scores
    df["typology_count"] = len(TYPOLOGIES)
    df["rule_signal_count"] = rule_signal_count
    df["triggered_rule_count"] = triggered_rule_counts
    df["max_typology_score"] = max_typology_scores
    df["avg_typology_score"] = avg_typology_scores
    df["triggered_ratio"] = triggered_ratios
    
    return df


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """Engineer features based on detected dataset format."""
    fmt = detect_dataset_format(df)
    if fmt == "creditcard":
        return engineer_features_creditcard(df)
    elif fmt == "transaction":
        return engineer_features_transaction(df)
    elif fmt == "ieee_cis":
        return engineer_features_ieee_cis(df)
    else:
        raise ValueError(f"Unsupported format: {fmt}")


def process_datasets_separately(input_dir: Path, output_path: Path) -> pd.DataFrame:
    """Process each dataset separately and combine engineered features."""
    all_engineered = []
    
    # Look for CSV files
    for csv_file in sorted(input_dir.glob("*.csv")):
        if csv_file.name.startswith("engineered"):
            continue  # Skip already engineered files
        if csv_file.name == "creditcard_2023.csv":
            continue  # Skip failed download
        
        logger.info("Processing %s...", csv_file)
        try:
            df = pd.read_csv(csv_file)
            logger.info("Loaded %d rows from %s", len(df), csv_file.name)
            
            # Engineer features
            df_engineered = engineer_features(df)
            
            # Extract only the engineered features and label
            label_col = "Class" if "Class" in df.columns else "is_fraud"
            features_to_keep = [
                "deterministic_score", "typology_count", "rule_signal_count",
                "triggered_rule_count", "max_typology_score", "avg_typology_score",
                "triggered_ratio", label_col
            ]
            df_subset = df_engineered[features_to_keep].copy()
            df_subset = df_subset.rename(columns={label_col: "label"})
            
            all_engineered.append(df_subset)
            logger.info("Engineered %d rows from %s", len(df_subset), csv_file.name)
            
        except Exception as e:
            logger.warning("Failed to process %s: %s", csv_file, e)
    
    if not all_engineered:
        raise ValueError("No datasets could be processed")
    
    logger.info("Combining %d engineered datasets...", len(all_engineered))
    combined = pd.concat(all_engineered, ignore_index=True)
    logger.info("Combined engineered dataset: %d rows", len(combined))
    
    # Save combined engineered data
    logger.info("Saving engineered data to %s...", output_path)
    combined.to_csv(output_path, index=False)
    logger.info("Saved %d rows with engineered features.", len(combined))
    
    return combined


def main():
    parser = argparse.ArgumentParser(description="Engineer features from multiple real fraud datasets")
    parser.add_argument("--input", type=Path, required=True, help="Input directory path")
    parser.add_argument("--output", type=Path, required=True, help="Output CSV file path")
    args = parser.parse_args()
    
    if not args.input.is_dir():
        raise ValueError(f"Input path is not a directory: {args.input}")
    
    combined = process_datasets_separately(args.input, args.output)
    
    # Print summary
    print(f"\nDataset summary:")
    print(f"  Total rows: {len(combined):,}")
    print(f"  Features: {list(combined.columns)}")
    print(f"  Label distribution:")
    print(f"    Fraud (1): {(combined['label'] == 1).sum():,} ({(combined['label'] == 1).mean():.2%})")
    print(f"    Legit (0): {(combined['label'] == 0).sum():,} ({(combined['label'] == 0).mean():.2%})")
    print(f"  File size: {args.output.stat().st_size / 1024 / 1024:.1f} MB")


if __name__ == "__main__":
    main()
