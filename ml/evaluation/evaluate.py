"""
Offline ML Model Evaluation, Calibration & Latency Benchmarking Utilities.
"""
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)


def compute_calibration_stats(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    n_bins: int = 10,
) -> Tuple[float, List[Dict[str, Any]]]:
    """Compute Expected Calibration Error (ECE) and binned reliability curve."""
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = max(len(y_true), 1)
    curve: List[Dict[str, Any]] = []

    for i in range(n_bins):
        lo, hi = float(bins[i]), float(bins[i + 1])
        if i == n_bins - 1:
            mask = (y_prob >= lo) & (y_prob <= hi)
        else:
            mask = (y_prob >= lo) & (y_prob < hi)
        count = int(mask.sum())
        if count > 0:
            mean_pred = float(y_prob[mask].mean())
            obs_rate = float(y_true[mask].mean())
            ece += (count / n) * abs(obs_rate - mean_pred)
            curve.append({
                "bin_lower": round(lo, 2),
                "bin_upper": round(hi, 2),
                "count": count,
                "mean_predicted_prob": round(mean_pred, 4),
                "observed_fraud_rate": round(obs_rate, 4),
            })

    return round(float(ece), 5), curve


def benchmark_single_request_latency(
    model: Any,
    X: np.ndarray,
    warmup: int = 20,
    repeats: int = 200,
) -> Dict[str, float]:
    """Measure warmed-up single-request inference latency (p50, p95, p99 in ms)."""
    if len(X) == 0:
        return {"p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0}

    n_rows = len(X)
    for i in range(warmup):
        model.predict_proba(X[i % n_rows : (i % n_rows) + 1])

    latencies_ms: List[float] = []
    for i in range(repeats):
        row = X[i % n_rows : (i % n_rows) + 1]
        t0 = time.perf_counter()
        model.predict_proba(row)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    arr = np.array(latencies_ms)
    return {
        "p50_ms": round(float(np.percentile(arr, 50)), 4),
        "p95_ms": round(float(np.percentile(arr, 95)), 4),
        "p99_ms": round(float(np.percentile(arr, 99)), 4),
    }


def select_optimal_threshold(
    model: Any,
    X_val: np.ndarray,
    y_val: np.ndarray,
    max_fp_per_1000: float = 15.0,
) -> float:
    """
    Tune decision threshold on validation data only, maximizing F1 subject to
    operational review capacity (`false_positives_per_1000 <= max_fp_per_1000`).
    """
    y_prob = model.predict_proba(X_val)[:, 1]
    n = max(len(y_val), 1)
    best_constrained = (0.5, -1.0)
    best_unconstrained = (0.5, -1.0)

    for thr in np.round(np.arange(0.10, 0.91, 0.05), 2):
        preds = (y_prob >= thr).astype(int)
        f1 = float(f1_score(y_val, preds, zero_division=0))
        fp = int(((preds == 1) & (y_val == 0)).sum())
        fp_per_1000 = (fp / n) * 1000.0
        if f1 > best_unconstrained[1]:
            best_unconstrained = (float(thr), f1)
        if fp_per_1000 <= max_fp_per_1000 and f1 > best_constrained[1]:
            best_constrained = (float(thr), f1)

    return best_constrained[0] if best_constrained[1] >= 0.0 else best_unconstrained[0]


def evaluate_fraud_model(
    model: Any,
    X: np.ndarray,
    y_true: np.ndarray,
    threshold: float = 0.5,
    amounts: Optional[np.ndarray] = None,
    fp_review_cost_inr: float = 150.0,
    measure_single_latency: bool = False,
) -> Dict[str, Any]:
    """Compute classification, calibration, operational cost, and latency metrics."""
    t0 = time.perf_counter()
    y_prob = model.predict_proba(X)[:, 1]
    batch_ms = (time.perf_counter() - t0) * 1000.0
    avg_batch_ms = batch_ms / max(len(X), 1)

    y_pred = (y_prob >= threshold).astype(int)

    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    fnr = fn / (fn + tp) if (fn + tp) > 0 else 0.0
    fp_per_1000 = (fp / max(len(y_true), 1)) * 1000.0

    roc_auc = roc_auc_score(y_true, y_prob) if len(np.unique(y_true)) > 1 else 0.0
    pr_auc = average_precision_score(y_true, y_prob) if len(np.unique(y_true)) > 1 else 0.0
    brier = brier_score_loss(y_true, y_prob)
    ece, cal_curve = compute_calibration_stats(y_true, y_prob, n_bins=10)

    fp_cost = float(fp) * fp_review_cost_inr
    fraud_loss_captured_ratio = 0.0
    fraud_value_captured_inr = 0.0
    total_fraud_value_inr = 0.0
    if amounts is not None:
        fraud_mask = y_true == 1
        total_fraud_value_inr = float(amounts[fraud_mask].sum())
        if total_fraud_value_inr > 0:
            fraud_value_captured_inr = float(amounts[(y_true == 1) & (y_pred == 1)].sum())
            fraud_loss_captured_ratio = fraud_value_captured_inr / total_fraud_value_inr

    result: Dict[str, Any] = {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc), 4),
        "pr_auc": round(float(pr_auc), 4),
        "brier_score": round(float(brier), 5),
        "expected_calibration_error": ece,
        "calibration_curve": cal_curve,
        "false_positive_rate": round(float(fpr), 4),
        "false_negative_rate": round(float(fnr), 4),
        "false_positives_per_1000": round(float(fp_per_1000), 2),
        "false_positive_cost_inr": round(fp_cost, 2),
        "fraud_value_captured_inr": round(fraud_value_captured_inr, 2),
        "total_fraud_value_inr": round(total_fraud_value_inr, 2),
        "fraud_loss_captured_ratio": round(float(fraud_loss_captured_ratio), 4),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
        "avg_inference_latency_ms": round(avg_batch_ms, 5),
        "threshold": float(threshold),
    }

    if measure_single_latency:
        result["single_request_latency_ms"] = benchmark_single_request_latency(model, X)

    return result


def evaluate_by_segments(
    model: Any,
    df: pd.DataFrame,
    feature_columns: List[str],
    threshold: float,
) -> Dict[str, Dict[str, Any]]:
    """Evaluate model across temporal halves and transaction amount segments."""
    segments: Dict[str, Dict[str, Any]] = {}
    if len(df) < 10:
        return segments

    mid = len(df) // 2
    slices = {
        "time_early": df.iloc[:mid],
        "time_late": df.iloc[mid:],
        "amount_lt_5k": df[df["amount"] < 5000],
        "amount_5k_25k": df[(df["amount"] >= 5000) & (df["amount"] < 25000)],
        "amount_gte_25k": df[df["amount"] >= 25000],
    }

    for seg_name, seg_df in slices.items():
        if len(seg_df) < 10 or seg_df["is_fraud"].nunique() < 2:
            continue
        m = evaluate_fraud_model(
            model,
            seg_df[feature_columns].to_numpy(),
            seg_df["is_fraud"].to_numpy(),
            threshold=threshold,
            amounts=seg_df["amount"].to_numpy(),
            measure_single_latency=False,
        )
        segments[seg_name] = {
            "samples": len(seg_df),
            "fraud_count": int(seg_df["is_fraud"].sum()),
            "precision": m["precision"],
            "recall": m["recall"],
            "pr_auc": m["pr_auc"],
            "false_positives_per_1000": m["false_positives_per_1000"],
        }
    return segments
