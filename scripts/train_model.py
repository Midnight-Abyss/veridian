#!/usr/bin/env python3
"""Train a fraud detection model and export to ONNX."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import struct
import time
from pathlib import Path

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models"
MODEL_DIR.mkdir(exist_ok=True)
ONNX_PATH = MODEL_DIR / "fraud_model.onnx"


def _generate_syntetic_fraud_data(n_samples: int = 50_000, seed: int = 42) -> tuple:
    """Generate realistic synthetic fraud dataset."""
    rng = np.random.default_rng(seed)

    # Feature definitions matching FeatureExtractor
    deterministic_score = rng.uniform(0, 1, n_samples)
    typology_count = rng.integers(1, 8, n_samples).astype(float)
    rule_signal_count = rng.integers(0, 10, n_samples).astype(float)
    triggered_rule_count = rng.integers(0, 8, n_samples).astype(float)
    max_typology_score = rng.uniform(0, 1, n_samples)
    avg_typology_score = rng.uniform(0, 1, n_samples)
    triggered_ratio = np.where(
        rule_signal_count > 0, triggered_rule_count / rule_signal_count, 0.0
    )

    # Label: fraud if score is high + unusual patterns
    risk_score = (
        deterministic_score * 0.40
        + max_typology_score * 0.25
        + triggered_ratio * 0.20
        + avg_typology_score * 0.15
    )
    # Add noise
    risk_score += rng.normal(0, 0.05, n_samples)
    risk_score = np.clip(risk_score, 0, 1)

    # Fraud label: score > 0.6 with some noise
    is_fraud = (risk_score > 0.6).astype(int)
    # Add ~8% false positives to make it realistic
    flip = rng.uniform(0, 1, n_samples) < 0.08
    is_fraud = np.where(flip, 1 - is_fraud, is_fraud)

    X = np.column_stack([
        deterministic_score,
        typology_count,
        rule_signal_count,
        triggered_rule_count,
        max_typology_score,
        avg_typology_score,
        triggered_ratio,
    ]).astype(np.float32)

    return X, is_fraud


def train_and_export():
    print("Generating synthetic fraud training data...")
    X, y = _generate_syntetic_fraud_data(n_samples=50_000)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    print(f"Training on {len(X_train)} samples, {y_train.sum()} fraud cases ({y_train.mean():.1%})...")
    scaler = StandardScaler()
    X_train_s = scaler.fit_transform(X_train).astype(np.float32)
    X_test_s = scaler.transform(X_test).astype(np.float32)

    model = GradientBoostingClassifier(
        n_estimators=200,
        max_depth=5,
        min_samples_split=20,
        learning_rate=0.1,
        random_state=42,
        verbose=1,
    )
    model.fit(X_train_s, y_train)

    train_acc = model.score(X_train_s, y_train)
    test_acc = model.score(X_test_s, y_test)
    print(f"Train accuracy: {train_acc:.3f} | Test accuracy: {test_acc:.3f}")

    # Save scaler + model metadata
    metadata = {
        "scaler_mean": scaler.mean_.tolist(),
        "scaler_scale": scaler.scale_.tolist(),
        "model_classes": model.classes_.tolist(),
        "feature_names": [
            "deterministic_score", "typology_count", "rule_signal_count",
            "triggered_rule_count", "max_typology_score", "avg_typology_score",
            "triggered_ratio",
        ],
        "n_estimators": model.n_estimators,
        "max_depth": model.max_depth,
        "trained_at": time.time(),
    }
    meta_path = MODEL_DIR / "fraud_model.meta.json"
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"Saved metadata: {meta_path}")

    # Export to ONNX
    try:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType

        initial_type = [("float_input", FloatTensorType([None, 7]))]
        onnx_model = convert_sklearn(
            model, initial_types=initial_type, target_opset=15
        )
        ONNX_PATH.write_bytes(onnx_model.SerializeToString())
        print(f"Exported ONNX model: {ONNX_PATH} ({ONNX_PATH.stat().st_size / 1024:.1f} KB)")
    except ImportError:
        print("skl2onnx not installed — saving model artifact directly")
        import pickle
        artifact = {"model": model, "scaler": scaler, "metadata": metadata}
        pickle_path = MODEL_DIR / "fraud_model.pkl"
        pickle_path.write_bytes(pickle.dumps(artifact))
        print(f"Saved pickle: {pickle_path}")


if __name__ == "__main__":
    train_and_export()
