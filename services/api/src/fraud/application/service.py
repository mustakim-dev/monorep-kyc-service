import asyncio
import math
import time
import uuid
import logging
from typing import List, Optional

from services.api.src.config import settings
from services.api.src.fraud.domain.enums import RiskLevel, AssessmentStatus
from services.api.src.fraud.domain.entities import FraudAssessmentResult
from services.api.src.fraud.domain.exceptions import (
    ModelNotLoadedError,
    CorruptModelArtifactError,
    PredictionFailedError,
)
from services.api.src.fraud.application.schemas import FraudScoreRequest, FraudScoreResponse
from services.api.src.fraud.application.features import TransactionFeatureExtractor
from services.api.src.fraud.infrastructure.model_registry import FraudModelRegistry, model_registry
from services.api.src.fraud.infrastructure.repository import FraudAssessmentRepository

logger = logging.getLogger("FraudPredictionService")


class FraudPredictionService:
    """
    Application service for real-time transaction fraud scoring.
    Coordinates feature extraction, ML inference, probability validation,
    configurable risk threshold mapping, explainability, and persistence.
    """
    def __init__(
        self,
        registry: Optional[FraudModelRegistry] = None,
        repository: Optional[FraudAssessmentRepository] = None,
        medium_threshold: Optional[float] = None,
        high_threshold: Optional[float] = None,
    ):
        self.registry = registry or model_registry
        self.repository = repository
        self.medium_threshold = (
            medium_threshold if medium_threshold is not None else settings.FRAUD_THRESHOLD_MEDIUM
        )
        self.high_threshold = (
            high_threshold if high_threshold is not None else settings.FRAUD_THRESHOLD_HIGH
        )

    def classify_risk(self, score: float) -> RiskLevel:
        if score >= self.high_threshold:
            return RiskLevel.HIGH
        if score >= self.medium_threshold:
            return RiskLevel.MEDIUM
        return RiskLevel.LOW

    @staticmethod
    def explain_risk_factors(features: dict, score: float) -> List[str]:
        factors: List[str] = []
        if features.get("device_location_risk") == 1:
            factors.append("Unrecognized new device combined with new location")
        else:
            if features.get("is_new_device") == 1:
                factors.append("Transaction initiated from an unrecognized device")
            if features.get("is_new_location") == 1:
                factors.append("Transaction initiated from a new geolocation")

        if features.get("high_velocity_flag") == 1:
            factors.append(f"High transaction velocity ({features['transaction_frequency']} txns in window)")

        if features.get("is_night_transaction") == 1:
            factors.append(f"Unusual off-hours transaction at hour {features['transaction_hour']}:00")

        if features.get("amount_to_avg_ratio", 1.0) >= 5.0:
            factors.append(f"Amount is {features['amount_to_avg_ratio']:.1f}x above baseline average")

        if features.get("failed_attempts", 0) >= 2:
            factors.append(f"Multiple recent failed attempts ({features['failed_attempts']})")

        if features.get("account_age_days", 30) < 7:
            factors.append(f"Newly created account ({features['account_age_days']} days old)")

        if not factors and score >= 0.30:
            factors.append("Elevated combined behavioral risk profile")
        return factors

    async def score_transaction(
        self,
        request: FraudScoreRequest,
        tenant_id: str,
        model_version: Optional[str] = None,
    ) -> FraudScoreResponse:
        start_t = time.perf_counter()
        ver = model_version or self.registry.default_version

        logger.info(
            f"Fraud assessment started for transaction_id={request.transaction_id}",
            extra={"tenant_id": tenant_id},
        )

        # 1. Extract and validate ordered features
        X, feature_dict = TransactionFeatureExtractor.extract(request)

        # 2. Load validated model artifact (do NOT silently return 0 if unavailable)
        try:
            model = self.registry.get_model(ver)
        except (ModelNotLoadedError, CorruptModelArtifactError) as e:
            logger.error(f"Fraud model initialization failure: {e}", extra={"tenant_id": tenant_id})
            raise

        # 3. Execute non-blocking async prediction and validate probability bounds
        try:
            probs = await asyncio.to_thread(model.predict_proba, X)
            fraud_prob = float(probs[0, 1])
        except Exception as e:
            logger.error(f"Model inference failure: {e}", extra={"tenant_id": tenant_id})
            raise PredictionFailedError(f"Fraud model prediction failed: {e}")

        if not math.isfinite(fraud_prob) or not (0.0 <= fraud_prob <= 1.0):
            raise PredictionFailedError(f"Model produced out-of-range probability: {fraud_prob}")

        fraud_prob_rounded = round(fraud_prob, 4)
        risk_level = self.classify_risk(fraud_prob_rounded)
        risk_factors = self.explain_risk_factors(feature_dict, fraud_prob_rounded)
        latency_ms = round((time.perf_counter() - start_t) * 1000.0, 3)
        assessment_id = str(uuid.uuid4())

        # 4. Persist audit record if repository is attached
        if self.repository is not None:
            result_entity = FraudAssessmentResult(
                assessment_id=assessment_id,
                transaction_id=request.transaction_id,
                tenant_id=tenant_id,
                fraud_score=fraud_prob_rounded,
                risk_level=risk_level,
                model_version=ver,
                status=AssessmentStatus.COMPLETED,
                risk_factors=risk_factors,
                features_used=feature_dict,
                latency_ms=latency_ms,
            )
            try:
                await self.repository.save(result_entity)
            except Exception as e:
                logger.error(
                    f"Database persistence failure for fraud assessment {assessment_id}: {e}",
                    extra={"tenant_id": tenant_id},
                )
                raise

        logger.info(
            f"Fraud assessment completed: txn={request.transaction_id} score={fraud_prob_rounded} "
            f"risk={risk_level.value} model={ver} latency_ms={latency_ms}",
            extra={"tenant_id": tenant_id},
        )

        return FraudScoreResponse(
            transaction_id=request.transaction_id,
            fraud_score=fraud_prob_rounded,
            risk_level=risk_level,
            model_version=ver,
            assessment_id=assessment_id,
            risk_factors=risk_factors,
        )
