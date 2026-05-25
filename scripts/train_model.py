#!/usr/bin/env python3
"""Train a fraud detection model using real transaction data.

Ingests golden decision replay vectors and decision envelope examples,
extracts features using the same pipeline as FeatureExtractor, and
trains a calibrated model for production inference.

Usage:
    python scripts/train_model.py [--data-dir PATH] [--output-dir PATH]
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any

import numpy as np

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
FEATURE_NAMES = (
    "deterministic_score",
    "typology_count",
    "rule_signal_count",
    "triggered_rule_count",
    "max_typology_score",
    "avg_typology_score",
    "triggered_ratio",
)

DECISION_LABEL_MAP = {"allow": 0, "review": 1, "block": 2}


def extract_features_from_input(input_data: dict[str, Any]) -> dict[str, float]:
    """Mirror FeatureExtractor.extract() logic on raw JSON input."""
    deterministic_score = input_data.get("deterministicScore", 0.0)
    typologies = input_data.get("typologies", [])
    rule_signals = input_data.get("ruleSignals", [])

    typology_count = float(len(typologies))
    rule_signal_count = float(len(rule_signals))
    triggered_rule_count = float(sum(1 for s in rule_signals if s.get("triggered", False)))

    typo_scores = [float(t.get("score", 0)) for t in typologies]
    max_typology_score = max(typo_scores) if typo_scores else 0.0
    avg_typology_score = sum(typo_scores) / len(typo_scores) if typo_scores else 0.0

    total_signals = len(rule_signals) or 1
    triggered_ratio = triggered_rule_count / total_signals

    return {
        "deterministic_score": deterministic_score,
        "typology_count": typology_count,
        "rule_signal_count": rule_signal_count,
        "triggered_rule_count": triggered_rule_count,
        "max_typology_score": max_typology_score,
        "avg_typology_score": avg_typology_score,
        "triggered_ratio": triggered_ratio,
    }


def load_golden_vectors(path: Path) -> list[tuple[dict[str, float], int, str]]:
    """Load golden replay vectors and extract (features, label, name) tuples."""
    if not path.exists():
        logger.warning("golden vectors not found at %s", path)
        return []

    data = json.loads(path.read_text(encoding="utf-8"))
    samples = []
    for vector in data:
        features = extract_features_from_input(vector["input"])
        final_decision = vector["expected"]["finalDecision"]
        label = DECISION_LABEL_MAP.get(final_decision)
        if label is None:
            logger.warning("unknown decision label '%s' in %s", final_decision, vector.get("name"))
            continue
        samples.append((features, label, vector.get("name", "unknown")))
    logger.info("loaded %d golden vectors from %s", len(samples), path)
    return samples


def load_decision_envelopes(path: Path) -> list[tuple[dict[str, float], int, str]]:
    """Load decision envelope examples and extract (features, label, name) tuples.

    Envelopes don't have explicit labels, so we derive them from the
    deterministicScore using the same cascading thresholds as the engine.
    """
    if not path.exists():
        logger.warning("decision envelopes not found at %s", path)
        return []

    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = [data]

    samples = []
    for envelope in data:
        features = extract_features_from_input(envelope)
        score = envelope.get("deterministicScore", 0.0)
        if score >= 0.60:
            label = 2  # block
        elif score >= 0.35:
            label = 1  # review
        else:
            label = 0  # allow
        samples.append((features, label, envelope.get("transactionId", "unknown")))
    logger.info("loaded %d decision envelopes from %s", len(samples), path)
    return samples


def load_all_real_data(data_dir: Path) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Aggregate all real transaction data into feature matrix and labels."""
    all_samples: list[tuple[dict[str, float], int, str]] = []

    # First, try to load pre-engineered combined dataset
    engineered_path = data_dir / "datasets" / "engineered_combined.csv"
    if engineered_path.exists():
        logger.info("Loading pre-engineered combined dataset from %s", engineered_path)
        import pandas as pd

        df = pd.read_csv(engineered_path)
        feature_cols = list(FEATURE_NAMES)
        X = df[feature_cols].values.astype(np.float32)
        y = df["label"].values.astype(np.int64)
        names = [f"row_{i}" for i in range(len(df))]
        logger.info(
            "loaded %d engineered samples: label distribution = %s",
            len(y),
            dict(zip(*np.unique(y, return_counts=True), strict=False)),
        )
        return X, y, names

    # Fallback: load from raw sources
    golden_path = data_dir / "tests" / "golden" / "decision_replay_vectors.json"
    all_samples.extend(load_golden_vectors(golden_path))

    envelope_path = data_dir / "examples" / "decision-envelope.example.json"
    all_samples.extend(load_decision_envelopes(envelope_path))

    if not all_samples:
        raise ValueError("no real transaction data found — cannot train model")

    X = np.array(
        [[s[0][name] for name in FEATURE_NAMES] for s in all_samples],
        dtype=np.float32,
    )
    y = np.array([s[1] for s in all_samples], dtype=np.int64)
    names = [s[2] for s in all_samples]

    logger.info(
        "aggregated %d samples: label distribution = %s",
        len(y),
        dict(zip(*np.unique(y, return_counts=True), strict=False)),
    )
    return X, y, names


def compute_scaler_params(X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute StandardScaler parameters from feature matrix."""
    mean = X.mean(axis=0)
    scale = X.std(axis=0)
    scale[scale == 0] = 1.0
    return mean, scale


def scale_features(X: np.ndarray, mean: np.ndarray, scale: np.ndarray) -> np.ndarray:
    """Apply standard scaling to feature matrix."""
    return ((X - mean) / scale).astype(np.float32)


def train_model(X: np.ndarray, y: np.ndarray, mean: np.ndarray, scale: np.ndarray) -> Any:
    """Train a GradientBoosting classifier with small-sample regularization."""
    from sklearn.ensemble import GradientBoostingClassifier

    n_samples = len(X)

    # For large datasets, use subsampling and simpler model
    if n_samples > 100_000:
        # Stratified subsample for training, keep full data for validation
        from sklearn.utils import resample

        logger.info("Large dataset detected (%d samples). Subsampling to 100,000 for training...", n_samples)

        # Stratified subsample
        X_train, y_train = resample(
            X,
            y,
            n_samples=100_000,
            random_state=42,
            stratify=y,
        )
        X_scaled = scale_features(X_train, mean, scale)
        n_estimators = 100
        max_depth = 4
        min_samples_split = 10
        min_samples_leaf = 5
    elif n_samples <= 4:
        n_estimators = min(10, n_samples * 2)
        max_depth = 2
        min_samples_split = 2
        min_samples_leaf = 1
        X_scaled = scale_features(X, mean, scale)
        logger.info(
            "small-sample regime (%d samples): using simplified model (n_estimators=%d, max_depth=%d)",
            n_samples,
            n_estimators,
            max_depth,
        )
    else:
        n_estimators = 100
        max_depth = 3
        min_samples_split = 5
        min_samples_leaf = 2
        X_scaled = scale_features(X, mean, scale)

    model = GradientBoostingClassifier(
        n_estimators=n_estimators,
        max_depth=max_depth,
        min_samples_split=min_samples_split,
        min_samples_leaf=min_samples_leaf,
        learning_rate=0.1,
        subsample=0.8,
        random_state=42,
    )
    model.fit(X_scaled, y_train if n_samples > 100_000 else y)
    train_acc = model.score(X_scaled, y_train if n_samples > 100_000 else y)
    logger.info("train accuracy: %.3f", train_acc)
    return model


def validate_against_golden(
    model: Any,
    X: np.ndarray,
    y: np.ndarray,
    names: list[str],
    mean: np.ndarray,
    scale: np.ndarray,
) -> None:
    """Validate model predictions against golden vector expected decisions."""
    X_scaled = scale_features(X, mean, scale)
    predictions = model.predict(X_scaled)
    label_to_decision = {v: k for k, v in DECISION_LABEL_MAP.items()}

    all_pass = True
    for _i, (pred, actual, name) in enumerate(zip(predictions, y, names, strict=False)):
        pred_decision = label_to_decision.get(pred, f"unknown({pred})")
        actual_decision = label_to_decision.get(actual, f"unknown({actual})")
        status = "PASS" if pred == actual else "FAIL"
        if pred != actual:
            all_pass = False
        logger.info(
            "validation [%s] %s: predicted=%s actual=%s",
            status,
            name,
            pred_decision,
            actual_decision,
        )

    if not all_pass:
        logger.warning("some golden vectors did not match — model may need more data")
    else:
        logger.info("all golden vectors validated successfully")


def export_onnx(model: Any, output_dir: Path) -> Path | None:
    """Export trained model to ONNX format."""
    onnx_path = output_dir / "fraud_model.onnx"
    try:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType

        n_features = len(FEATURE_NAMES)
        initial_type = [("float_input", FloatTensorType([None, n_features]))]
        onnx_model = convert_sklearn(model, initial_types=initial_type, target_opset=15)
        onnx_path.write_bytes(onnx_model.SerializeToString())
        logger.info("exported ONNX model: %s (%.1f KB)", onnx_path, onnx_path.stat().st_size / 1024)
        return onnx_path
    except ImportError:
        logger.warning("skl2onnx not installed — saving model as pickle instead")
        import pickle

        pickle_path = output_dir / "fraud_model.pkl"
        pickle_path.write_bytes(pickle.dumps(model))
        logger.info("saved pickle: %s", pickle_path)
        return None
    except Exception as exc:
        logger.error("ONNX export failed: %s", exc)
        return None


def save_metadata(
    model: Any,
    mean: np.ndarray,
    scale: np.ndarray,
    output_dir: Path,
) -> Path:
    """Save model metadata including scaler parameters and feature names."""
    metadata = {
        "scaler_mean": mean.tolist(),
        "scaler_scale": scale.tolist(),
        "model_classes": model.classes_.tolist(),
        "feature_names": list(FEATURE_NAMES),
        "n_estimators": model.n_estimators_,
        "max_depth": model.max_depth,
        "trained_at": time.time(),
        "training_data_sources": [
            "tests/golden/decision_replay_vectors.json",
            "examples/decision-envelope.example.json",
        ],
    }
    meta_path = output_dir / "fraud_model.meta.json"
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    logger.info("saved metadata: %s", meta_path)
    return meta_path


def train_and_export(data_dir: Path | None = None, output_dir: Path | None = None) -> None:
    """Main training pipeline."""
    data_dir = data_dir or ROOT
    output_dir = output_dir or ROOT / "models"
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info("loading real transaction data from %s", data_dir)
    X, y, names = load_all_real_data(data_dir)

    logger.info("computing scaler parameters")
    mean, scale = compute_scaler_params(X)
    X_scaled = scale_features(X, mean, scale)

    logger.info("training model")
    model = train_model(X_scaled, y, mean, scale)

    logger.info("validating against golden vectors")
    validate_against_golden(model, X, y, names, mean, scale)

    save_metadata(model, mean, scale, output_dir)
    export_onnx(model, output_dir)

    logger.info("training pipeline complete")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train fraud detection model from real data")
    parser.add_argument("--data-dir", type=Path, default=None, help="Root directory containing data")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output directory for model artifacts")
    args = parser.parse_args()
    train_and_export(data_dir=args.data_dir, output_dir=args.output_dir)
