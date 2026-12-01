import json
import logging
import os
from typing import Dict, Any, Optional

from ml.training.train import train_and_evaluate
from services.api.src.fraud.infrastructure.model_registry import FraudModelRegistry

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("RetrainAndPromote")


def _log_to_mlflow(metadata: Dict[str, Any], artifact_dir: str, tracking_uri: Optional[str]) -> bool:
    if not tracking_uri:
        return False
    try:
        import mlflow  # type: ignore

        mlflow.set_tracking_uri(tracking_uri)
        mlflow.set_experiment("feonk-fraud-detection")
        with mlflow.start_run(run_name=f"retrain-{metadata['model_version']}"):
            mlflow.log_params(
                {
                    "model_version": metadata["model_version"],
                    "algorithm": metadata["selected_algorithm"],
                    "dataset_id": metadata["dataset_id"],
                }
            )
            test_m = metadata.get("held_out_test_metrics", {})
            mlflow.log_metrics(
                {
                    "precision": float(test_m.get("precision", 0.0)),
                    "recall": float(test_m.get("recall", 0.0)),
                    "f1_score": float(test_m.get("f1_score", 0.0)),
                    "pr_auc": float(test_m.get("pr_auc", 0.0)),
                    "roc_auc": float(test_m.get("roc_auc", 0.0)),
                    "false_positive_rate": float(test_m.get("false_positive_rate", 1.0)),
                }
            )
            mlflow.log_artifact(os.path.join(artifact_dir, "metadata.json"))
        return True
    except Exception as exc:
        logger.warning(f"MLflow logging skipped/failed: {exc}")
        return False


def retrain_and_evaluate_challenger(
    artifact_base_dir: str = "ml/artifacts",
    challenger_version: str = "v2",
    min_pr_auc: float = 0.90,
    max_fpr: float = 0.05,
    n_samples: int = 20000,
    random_state: int = 42,
) -> Dict[str, Any]:
    """
    Trains a challenger fraud model, logs optional MLflow metrics, and promotes
    it ONLY if it passes acceptance thresholds and beats/matches the current champion.
    """
    challenger_dir = os.path.join(artifact_base_dir, challenger_version)
    meta = train_and_evaluate(
        artifact_dir=challenger_dir,
        n_samples=n_samples,
        random_state=random_state,
    )
    meta["model_version"] = challenger_version

    test_metrics = meta.get("held_out_test_metrics", {})
    pr_auc = float(test_metrics.get("pr_auc", 0.0))
    fpr = float(test_metrics.get("false_positive_rate", 1.0))

    registry = FraudModelRegistry(artifact_base_dir=artifact_base_dir)
    try:
        champion_meta = registry.get_metadata()
        champion_pr_auc = float(champion_meta.get("held_out_test_metrics", {}).get("pr_auc", 0.0))
    except Exception:
        champion_pr_auc = 0.0

    passed_gate = pr_auc >= min_pr_auc and fpr <= max_fpr and pr_auc >= (champion_pr_auc - 0.01)
    meta["approved_for_serving"] = passed_gate
    with open(os.path.join(challenger_dir, "metadata.json"), "w") as f:
        json.dump(meta, f, indent=2)

    mlflow_logged = _log_to_mlflow(meta, challenger_dir, os.getenv("MLFLOW_TRACKING_URI"))

    promoted = False
    if passed_gate:
        registry.promote_model(challenger_version)
        promoted = True
        logger.info(f"Challenger '{challenger_version}' passed gate (PR-AUC={pr_auc}, FPR={fpr}) and was promoted.")
    else:
        logger.warning(
            f"Challenger '{challenger_version}' rejected (PR-AUC={pr_auc}, FPR={fpr}, champion_PR_AUC={champion_pr_auc})."
        )

    return {
        "challenger_version": challenger_version,
        "pr_auc": pr_auc,
        "false_positive_rate": fpr,
        "passed_gate": passed_gate,
        "promoted": promoted,
        "mlflow_logged": mlflow_logged,
    }


if __name__ == "__main__":
    result = retrain_and_evaluate_challenger()
    print(json.dumps(result, indent=2))
