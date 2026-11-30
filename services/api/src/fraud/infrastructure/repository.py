from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from services.api.src.models.entities import FraudAssessment
from services.api.src.fraud.domain.entities import FraudAssessmentResult
from services.api.src.fraud.domain.exceptions import FraudPersistenceError


class FraudAssessmentRepository:
    """
    Repository Pattern for persisting and querying fraud risk assessments
    while strictly preserving tenant isolation.
    """
    def __init__(self, session: AsyncSession):
        self.session = session

    async def save(self, assessment: FraudAssessmentResult) -> FraudAssessment:
        db_record = FraudAssessment(
            id=assessment.assessment_id,
            tenant_id=assessment.tenant_id,
            transaction_id=assessment.transaction_id,
            fraud_score=assessment.fraud_score,
            risk_level=assessment.risk_level.value,
            model_version=assessment.model_version,
            status=assessment.status.value,
            risk_factors=assessment.risk_factors,
            features_snapshot=assessment.features_used,
            latency_ms=assessment.latency_ms,
        )
        try:
            self.session.add(db_record)
            await self.session.commit()
            await self.session.refresh(db_record)
            return db_record
        except SQLAlchemyError as e:
            await self.session.rollback()
            raise FraudPersistenceError(f"Failed to persist fraud assessment: {e}") from e

    async def get_by_transaction_id(
        self, tenant_id: str, transaction_id: str
    ) -> List[FraudAssessment]:
        try:
            stmt = (
                select(FraudAssessment)
                .where(
                    FraudAssessment.tenant_id == tenant_id,
                    FraudAssessment.transaction_id == transaction_id,
                )
                .order_by(FraudAssessment.created_at.desc())
            )
            res = await self.session.execute(stmt)
            return list(res.scalars().all())
        except SQLAlchemyError as e:
            raise FraudPersistenceError(f"Failed to query fraud assessments: {e}") from e
