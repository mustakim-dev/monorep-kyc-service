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
    _inference_semaphore = asyncio.Semaphore(50)
    _shadow_semaphore = asyncio.Semaphore(10)
    MAX_SHADOW_IN_FLIGHT = 64
    shadow_stats = {
        "in_flight": 0,
        "completed": 0,
        "dropped": 0,
        "failed": 0,
        "agreement_count": 0,
    }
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

    async def _run_shadow_inference(
        self,
        shadow_ver: str,
        X,
        champion_risk_level: RiskLevel,
        tenant_id: str,
    ) -> None:
        """Execute shadow scoring under bounded concurrency without blocking champion response."""
        t0 = time.perf_counter()
        try:
            async with self._shadow_semaphore:
                shadow_model = self.registry.get_model(shadow_ver)
                shadow_probs = await asyncio.to_thread(shadow_model.predict_proba, X)
                shadow_prob = round(float(shadow_probs[0, 1]), 4)
                shadow_risk = self.classify_risk(shadow_prob)
                agreed = shadow_risk == champion_risk_level
                FraudPredictionService.shadow_stats["completed"] += 1
                if agreed:
                    FraudPredictionService.shadow_stats["agreement_count"] += 1
                logger.info(
                    "[Shadow Inference] shadow_ver=%s agreed=%s latency_ms=%.2f queue_depth=%d",
                    shadow_ver,
                    agreed,
                    (time.perf_counter() - t0) * 1000.0,
                    FraudPredictionService.shadow_stats["in_flight"],
                    extra={"tenant_id": tenant_id},
                )
        except Exception as shadow_exc:
            FraudPredictionService.shadow_stats["failed"] += 1
            logger.warning(f"[Shadow Inference] Non-fatal shadow error: {shadow_exc}")
        finally:
            FraudPredictionService.shadow_stats["in_flight"] = max(
                0, FraudPredictionService.shadow_stats["in_flight"] - 1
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

        # 3. Execute bounded non-blocking async prediction and validate probability bounds
        try:
            async with self._inference_semaphore:
                probs = await asyncio.to_thread(model.predict_proba, X)
            fraud_prob = float(probs[0, 1])
        except Exception as e:
            logger.error(f"Model inference failure: {e}", extra={"tenant_id": tenant_id})
            raise PredictionFailedError(f"Fraud model prediction failed: {e}")

        if not math.isfinite(fraud_prob) or not (0.0 <= fraud_prob <= 1.0):
            raise PredictionFailedError(f"Model produced out-of-range probability: {fraud_prob}")

        fraud_prob_rounded = round(fraud_prob, 4)
        risk_level = self.classify_risk(fraud_prob_rounded)

        # Optional non-blocking background shadow inference (never blocks champion latency or logs raw PII/scores)
        shadow_ver = getattr(self.registry, "shadow_version", None)
        if shadow_ver and shadow_ver != ver:
            if FraudPredictionService.shadow_stats["in_flight"] >= self.MAX_SHADOW_IN_FLIGHT:
                FraudPredictionService.shadow_stats["dropped"] += 1
            else:
                FraudPredictionService.shadow_stats["in_flight"] += 1
                asyncio.create_task(
                    self._run_shadow_inference(
                        shadow_ver=shadow_ver,
                        X=X,
                        champion_risk_level=risk_level,
                        tenant_id=tenant_id,
                    )
                )
        risk_factors = self.explain_risk_factors(feature_dict, fraud_prob_rounded)
        latency_ms = round((time.perf_counter() - start_t) * 1000.0, 3)
        assessment_id = str(uuid.uuid4())

        # 4. Evaluate configurable Velocity / Geo-Anomaly / Device Fingerprint rules
        triggered_rules: List[str] = []
        rule_points = 0
        compliance_alert_id: Optional[str] = None
        compliance_notified = False

        from services.api.src.fraud.application.rule_engine import ConfigurableRuleEngine, DEFAULT_RULES
        rules_to_eval = DEFAULT_RULES
        if self.repository is not None:
            from sqlalchemy import select
            from services.api.src.models.entities import FraudRule, ComplianceAlert
            from services.api.src.core.outbox import outbox

            r_res = await self.repository.session.execute(
                select(FraudRule).where(FraudRule.tenant_id == tenant_id)
            )
            db_rules = list(r_res.scalars().all())
            if db_rules:
                rules_to_eval = [
                    {
                        "rule_code": r.rule_code,
                        "name": r.name,
                        "rule_type": r.rule_type,
                        "threshold_config": r.threshold_config,
                        "risk_points": r.risk_points,
                        "is_active": r.is_active,
                    }
                    for r in db_rules
                ]

        triggered_rules, rule_points = ConfigurableRuleEngine.evaluate(
            request=request,
            feature_dict=feature_dict,
            rules=rules_to_eval,
        )
        if rule_points >= 60 and risk_level != RiskLevel.HIGH:
            risk_level = RiskLevel.HIGH

        # 5. Persist audit record if repository is attached
        if self.repository is not None:
            combined_factors = risk_factors + [r for r in triggered_rules if r not in risk_factors]
            result_entity = FraudAssessmentResult(
                assessment_id=assessment_id,
                transaction_id=request.transaction_id,
                tenant_id=tenant_id,
                fraud_score=fraud_prob_rounded,
                risk_level=risk_level,
                model_version=ver,
                status=AssessmentStatus.COMPLETED,
                risk_factors=combined_factors,
                features_used=feature_dict,
                latency_ms=latency_ms,
            )
            try:
                await self.repository.save(result_entity)

                # 6. Auto-flag and notify compliance team on HIGH risk transactions
                if risk_level == RiskLevel.HIGH or rule_points >= 50:
                    severity = "CRITICAL" if (fraud_prob_rounded >= 0.85 or rule_points >= 70) else "HIGH"
                    alert = ComplianceAlert(
                        tenant_id=tenant_id,
                        assessment_id=assessment_id,
                        transaction_id=request.transaction_id,
                        severity=severity,
                        fraud_score=fraud_prob_rounded,
                        triggered_rules=triggered_rules,
                        notification_status="SENT",
                        notification_channels=["OUTBOX_KAFKA", "COMPLIANCE_ALERT_QUEUE"],
                        status="OPEN",
                    )
                    self.repository.session.add(alert)
                    await outbox.enqueue(
                        session=self.repository.session,
                        tenant_id=tenant_id,
                        topic="fraud.high_risk.flagged",
                        payload={
                            "alert_id": alert.id,
                            "assessment_id": assessment_id,
                            "transaction_id": request.transaction_id,
                            "severity": severity,
                            "fraud_score": fraud_prob_rounded,
                            "triggered_rules": triggered_rules,
                        },
                    )
                    await self.repository.session.commit()
                    try:
                        from services.api.src.core.notification_dispatcher import (
                            dispatch_compliance_webhooks,
                            send_compliance_email_alert,
                        )
                        await dispatch_compliance_webhooks(
                            session=self.repository.session,
                            tenant_id=tenant_id,
                            event_type="fraud.high_risk.flagged",
                            payload={
                                "alert_id": alert.id,
                                "assessment_id": assessment_id,
                                "transaction_id": request.transaction_id,
                                "severity": severity,
                                "fraud_score": fraud_prob_rounded,
                                "triggered_rules": triggered_rules,
                            },
                        )
                        await asyncio.to_thread(
                            send_compliance_email_alert,
                            f"[FEONK {severity}] High-Risk Transaction Alert {request.transaction_id}",
                            f"Alert ID: {alert.id}\nTenant: {tenant_id}\nTransaction: {request.transaction_id}\n"
                            f"Fraud Score: {fraud_prob_rounded}\nRules: {', '.join(triggered_rules) or 'ML High-Risk Threshold'}",
                        )
                    except Exception as wh_exc:
                        logger.warning(f"Non-fatal notification dispatch note: {wh_exc}")
                    compliance_alert_id = alert.id
                    compliance_notified = True
            except Exception as e:
                logger.error(
                    f"Database persistence failure for fraud assessment {assessment_id}: {e}",
                    extra={"tenant_id": tenant_id},
                )
                raise

        logger.info(
            f"Fraud assessment completed: txn={request.transaction_id} score={fraud_prob_rounded} "
            f"risk={risk_level.value} rules={len(triggered_rules)} alert={compliance_alert_id} "
            f"model={ver} latency_ms={latency_ms}",
            extra={"tenant_id": tenant_id},
        )

        return FraudScoreResponse(
            transaction_id=request.transaction_id,
            fraud_score=fraud_prob_rounded,
            fraud_probability=fraud_prob_rounded,
            risk_score=int(round(fraud_prob_rounded * 100)),
            risk_level=risk_level,
            prediction="FRAUDULENT" if risk_level == RiskLevel.HIGH else "LEGITIMATE",
            model_version=ver,
            assessment_id=assessment_id,
            risk_factors=risk_factors,
            triggered_rules=triggered_rules,
            rule_risk_points=rule_points,
            compliance_alert_id=compliance_alert_id,
            compliance_notified=compliance_notified,
        )
