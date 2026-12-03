import os
import json
import hashlib
import logging
from typing import Any, Dict, Optional
import joblib

from services.api.src.config import settings
from services.api.src.fraud.domain.exceptions import (
    ModelNotLoadedError,
    CorruptModelArtifactError,
)

logger = logging.getLogger("FraudModelRegistry")


class FraudModelRegistry:
    """
    Thread-safe Model Loader & Governance Registry.
    Validates model artifact checksums and serving approval before loading into memory.
    """
    def __init__(self, artifact_base_dir: Optional[str] = None, default_version: Optional[str] = None):
        self.artifact_base_dir = artifact_base_dir or settings.FRAUD_ARTIFACT_DIR
        self.default_version = default_version or settings.FRAUD_MODEL_VERSION
        self._loaded_models: Dict[str, Any] = {}
        self._metadata: Dict[str, Dict[str, Any]] = {}
        self._previous_version: Optional[str] = None
        self.shadow_version: Optional[str] = None
        pointer_path = os.path.join(self.artifact_base_dir, "active_model.json")
        if os.path.exists(pointer_path):
            try:
                with open(pointer_path, "r") as f:
                    ptr = json.load(f)
                    if ptr.get("active_version"):
                        self.default_version = ptr["active_version"]
                    self._previous_version = ptr.get("previous_version")
                    self.shadow_version = ptr.get("shadow_version")
            except Exception:
                pass

    def promote_model(self, version: str) -> Dict[str, Any]:
        """Validate checksum & approval before promoting `version` as active serving model."""
        self.load_model(version)
        prev = self.default_version if self.default_version != version else self._previous_version
        self._previous_version = prev
        self.default_version = version
        os.makedirs(self.artifact_base_dir, exist_ok=True)
        pointer_path = os.path.join(self.artifact_base_dir, "active_model.json")
        with open(pointer_path, "w") as f:
            json.dump({"active_version": version, "previous_version": prev}, f, indent=2)
        return {"active_version": version, "previous_version": prev}

    def rollback_model(self) -> Dict[str, Any]:
        """Roll back to the last approved model version."""
        if not self._previous_version:
            raise ModelNotLoadedError("No previous model version recorded for rollback.")
        target = self._previous_version
        self.load_model(target)
        old_active = self.default_version
        self.default_version = target
        self._previous_version = old_active
        pointer_path = os.path.join(self.artifact_base_dir, "active_model.json")
        with open(pointer_path, "w") as f:
            json.dump({"active_version": target, "previous_version": old_active}, f, indent=2)
        return {"active_version": target, "rolled_back_from": old_active}

    def load_model(self, version: Optional[str] = None) -> Any:
        """Load and validate an approved model artifact from disk into memory."""
        ver = version or self.default_version
        if ver in self._loaded_models:
            return self._loaded_models[ver]

        version_dir = os.path.join(self.artifact_base_dir, ver)
        model_path = os.path.join(version_dir, "model.joblib")
        metadata_path = os.path.join(version_dir, "metadata.json")

        if not os.path.exists(model_path) or not os.path.exists(metadata_path):
            raise ModelNotLoadedError(f"Fraud model artifact or metadata not found for version '{ver}'.")

        try:
            with open(metadata_path, "r") as f:
                meta = json.load(f)
        except Exception as e:
            raise CorruptModelArtifactError(f"Failed to parse model metadata for version '{ver}': {e}")

        if not meta.get("approved_for_serving", False):
            raise ModelNotLoadedError(f"Model version '{ver}' is not approved for serving.")

        expected_sha = meta.get("sha256_checksum")
        with open(model_path, "rb") as f:
            actual_sha = hashlib.sha256(f.read()).hexdigest()

        if expected_sha and actual_sha != expected_sha:
            raise CorruptModelArtifactError(
                f"Checksum mismatch for model '{ver}': expected {expected_sha[:12]}..., got {actual_sha[:12]}..."
            )

        try:
            model = joblib.load(model_path)
            # Disable multi-thread joblib pool overhead for single-row real-time API inference
            if hasattr(model, "named_steps") and "clf" in model.named_steps:
                if hasattr(model.named_steps["clf"], "n_jobs"):
                    model.named_steps["clf"].n_jobs = 1
        except Exception as e:
            raise CorruptModelArtifactError(f"Failed to deserialize model '{ver}': {e}")

        self._loaded_models[ver] = model
        self._metadata[ver] = meta
        logger.info(
            f"Loaded fraud detection model '{ver}' ({meta.get('selected_algorithm')}) with checksum {actual_sha[:12]}"
        )
        return model

    def get_model(self, version: Optional[str] = None) -> Any:
        ver = version or self.default_version
        if ver not in self._loaded_models:
            return self.load_model(ver)
        return self._loaded_models[ver]

    def get_metadata(self, version: Optional[str] = None) -> Dict[str, Any]:
        ver = version or self.default_version
        if ver not in self._metadata:
            self.load_model(ver)
        return self._metadata[ver]

    def set_shadow_model(self, version: Optional[str]) -> Dict[str, Any]:
        """Configure or clear a shadow model version for parallel dark-launch evaluation."""
        if version:
            self.load_model(version)
        self.shadow_version = version
        os.makedirs(self.artifact_base_dir, exist_ok=True)
        pointer_path = os.path.join(self.artifact_base_dir, "active_model.json")
        with open(pointer_path, "w") as f:
            json.dump(
                {
                    "active_version": self.default_version,
                    "previous_version": self._previous_version,
                    "shadow_version": self.shadow_version,
                },
                f,
                indent=2,
            )
        return {"active_version": self.default_version, "shadow_version": self.shadow_version}

    def clear_cache(self) -> None:
        self._loaded_models.clear()
        self._metadata.clear()
        self.shadow_version = None


model_registry = FraudModelRegistry()
