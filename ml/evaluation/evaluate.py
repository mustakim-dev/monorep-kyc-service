"""
Model Evaluation Metrics & Benchmarking Utilities.
Evaluates imbalanced fraud classification using Precision, Recall, F1,
PR-AUC, ROC-AUC, Confusion Matrix, FPR, FNR, and Inference Latency.
"""
import time
from typing import Dict, Any
import numpy as np
from sklearn.metrics import (
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    average_precision_score,
    confusion_matrix,
)


def evaluate_fraud_model(model: Any, X: np.ndarray, y_true: np.ndarray, threshold: float = 0.5) -> Dict[str, Any]:
    """Evaluate a trained classifier on a dataset and return comprehensive fraud metrics."""
    start_t = time.perf_counter()
    y_prob = model.predict_proba(X)[:, 1]
    total_infer_ms = (time.perf_counter() - start_t) * 1000.0
    avg_latency_ms = total_infer_ms / max(len(X), 1)

    y_pred = (y_prob >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()

    fpr = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0
    fnr = float(fn / (fn + tp)) if (fn + tp) > 0 else 0.0

    return {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
        "false_positive_rate": round(fpr, 4),
        "false_negative_rate": round(fnr, 4),
        "confusion_matrix": {
            "tn": int(tn),
            "fp": int(fp),
            "fn": int(fn),
            "tp": int(tp),
        },
        "avg_inference_latency_ms": round(avg_latency_ms, 5),
        "threshold": threshold,
    }
