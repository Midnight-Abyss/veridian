#!/usr/bin/env python3
"""Train a dummy ONNX model for the Deus Oculus ML Backend.
This script demonstrates how to export a scikit-learn model to ONNX for scoring.

Requirements:
    pip install scikit-learn onnx skl2onnx
"""

import os

import numpy as np

try:
    from skl2onnx import convert_sklearn
    from skl2onnx.common.data_types import FloatTensorType
    from sklearn.linear_model import LogisticRegression
except ImportError:
    print("Please install required packages: pip install scikit-learn onnx skl2onnx")
    exit(1)


def main():
    # 7 features to match ONNXModelBackend extraction
    # 1. deterministic_score
    # 2. typology_count
    # 3. rule_signal_count
    # 4. triggered_rule_count
    # 5. max_typology_score
    # 6. avg_typology_score
    # 7. triggered_ratio

    # Generate random training data
    np.random.seed(42)
    x_train = np.random.rand(1000, 7).astype(np.float32)

    # Create a synthetic target: if sum of weights is > threshold, it's fraud (1)
    weights = np.array([0.4, 0.05, 0.05, 0.1, 0.2, 0.1, 0.1])
    y_train = (x_train.dot(weights) > 0.6).astype(np.int64)

    # Train logistic regression
    print("Training LogisticRegression dummy model...")
    model = LogisticRegression()
    model.fit(x_train, y_train)

    # Convert and export to ONNX
    print("Exporting to ONNX...")
    initial_type = [("float_input", FloatTensorType([None, 7]))]
    onx = convert_sklearn(model, initial_types=initial_type)

    out_dir = os.path.join(os.path.dirname(__file__), "..", "models")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "fraud_advisory_v1.onnx")

    with open(out_path, "wb") as f:
        f.write(onx.SerializeToString())

    print(f"✅ ONNX model saved to {out_path}")
    print("Load it in Deus Oculus by setting the backend to ONNXModelBackend(model_path)")


if __name__ == "__main__":
    main()
