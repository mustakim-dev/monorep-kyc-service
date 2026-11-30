import os
import json
import pytest
import numpy as np
from unittest.mock import MagicMock

from services.api.src.fraud.infrastructure.model_registry import FraudModelRegistry
from services.api.src.fraud.application.service import FraudPredictionService
from services.api.src.fraud.application.schemas import FraudScoreRequest
from services.api.src.fraud.domain.enums import RiskLevel
from services.api.src.fraud.domain.exceptions import (
    ModelNotLoadedError,
    CorruptModelArtifactError,
    PredictionFailedError,
)


def test_model_registry_loads_valid_v1_artifact():
    reg = FraudModelRegistry(artifact_base_dir="ml/artifacts", default_version="v1")
    model = reg.load_model("v1")
    meta = reg.get_metadata("v1")
    assert model is not None
    assert meta["model_version"] == "v1"
    assert meta["approved_for_serving"] is True


def test_model_registry_missing_version_raises():
    reg = FraudModelRegistry(artifact_base_dir="ml/artifacts", default_version="v999")
    with pytest.raises(ModelNotLoadedError):
        reg.load_model("v999")


def test_model_registry_detects_corrupt_checksum(tmp_path):
    ver_dir = tmp_path / "v1"
    ver_dir.mkdir()
    model_file = ver_dir / "model.joblib"
    model_file.write_bytes(b"corrupted_binary_content")
    meta_file = ver_dir / "metadata.json"
    meta_file.write_text(json.dumps({
        "model_version": "v1",
        "approved_for_serving": True,
        "sha256_checksum": "0" * 64,
    }))
    reg = FraudModelRegistry(artifact_base_dir=str(tmp_path), default_version="v1")
    with pytest.raises(CorruptModelArtifactError):
        reg.load_model("v1")


def test_risk_level_threshold_classification():
    svc = FraudPredictionService(medium_threshold=0.30, high_threshold=0.70)
    assert svc.classify_risk(0.00) == RiskLevel.LOW
    assert svc.classify_risk(0.29) == RiskLevel.LOW
    assert svc.classify_risk(0.30) == RiskLevel.MEDIUM
    assert svc.classify_risk(0.69) == RiskLevel.MEDIUM
    assert svc.classify_risk(0.70) == RiskLevel.HIGH
    assert svc.classify_risk(0.99) == RiskLevel.HIGH


@pytest.mark.asyncio
async def test_service_rejects_invalid_model_probability():
    mock_model = MagicMock()
    mock_model.predict_proba.return_value = np.array([[0.1, 1.5]])  # Invalid > 1.0
    mock_registry = MagicMock()
    mock_registry.default_version = "v1"
    mock_registry.get_model.return_value = mock_model

    svc = FraudPredictionService(registry=mock_registry, repository=None)
    req = FraudScoreRequest(
        transaction_id="TXN_BAD_PROB",
        amount=1000.0,
        transaction_hour=12,
        transaction_frequency=1,
        is_new_device=False,
        is_new_location=False,
    )
    with pytest.raises(PredictionFailedError):
        await svc.score_transaction(req, tenant_id="tenant-test")


def test_explain_risk_factors_coverage():
    # New device only
    f1 = FraudPredictionService.explain_risk_factors({"is_new_device": 1, "is_new_location": 0}, 0.4)
    assert any("unrecognized device" in s.lower() for s in f1)

    # New location only
    f2 = FraudPredictionService.explain_risk_factors({"is_new_device": 0, "is_new_location": 1}, 0.4)
    assert any("geolocation" in s.lower() for s in f2)

    # Failed attempts + new account
    f3 = FraudPredictionService.explain_risk_factors({"failed_attempts": 3, "account_age_days": 2}, 0.8)
    assert any("failed attempts" in s.lower() for s in f3)
    assert any("newly created account" in s.lower() for s in f3)

    # Generic elevated behavioral risk
    f4 = FraudPredictionService.explain_risk_factors({}, 0.35)
    assert any("elevated combined" in s.lower() for s in f4)


def test_model_registry_unapproved_and_invalid_json(tmp_path):
    ver_dir = tmp_path / "v1"
    ver_dir.mkdir()
    (ver_dir / "model.joblib").write_bytes(b"dummy")
    (ver_dir / "metadata.json").write_text("{bad json")

    reg = FraudModelRegistry(artifact_base_dir=str(tmp_path), default_version="v1")
    with pytest.raises(CorruptModelArtifactError):
        reg.load_model("v1")

    (ver_dir / "metadata.json").write_text(json.dumps({"approved_for_serving": False}))
    with pytest.raises(ModelNotLoadedError):
        reg.load_model("v1")

