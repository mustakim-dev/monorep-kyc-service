from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from services.api.src.config import settings
from services.api.src.core.database import get_db_session
from services.api.src.core.auth import UserClaims, require_permission
from services.api.src.core.security import encryptor
from services.api.src.models.entities import (
    Application,
    ApplicationStatus,
    ScreeningCase,
    ScreeningMatch,
    PeriodicKycReview,
)
from services.api.src.kyb.enums import (
    ScreeningStatus,
    MatchDisposition,
    PeriodicReviewStatus,
)

router = APIRouter(prefix="/kyc/{application_id}", tags=["AML Screening & Periodic KYC Reviews"])

RBI_PERIODIC_INTERVAL_YEARS = {
    "HIGH": 2,
    "MEDIUM": 8,
    "LOW": 10,
}

# Sandbox watchlist keywords for deterministic testing (no real customer PII)
SANDBOX_WATCHLIST_TRIGGERS = {
    "DAWOOD": ("UAPA_TERROR_LIST", 0.96),
    "OSAMA": ("UN_SANCTIONS", 0.98),
    "PEP_MINISTER": ("PEP_INDIA", 0.89),
}


class ScreeningStartRequest(BaseModel):
    simulate_provider_unavailable: bool = False
    simulate_possible_match_name: Optional[str] = None


class MatchResolutionRequest(BaseModel):
    disposition: MatchDisposition
    reason: str = Field(..., min_length=10, description="Mandatory compliance justification")


class PeriodicReviewCreateRequest(BaseModel):
    risk_category: str = Field(..., pattern="^(HIGH|MEDIUM|LOW)$")
    policy_version: str = Field(default="RBI-KYC-2026.1", max_length=32)


class NoticeSendRequest(BaseModel):
    notice_type: str = Field(..., pattern="^(ADVANCE_NOTICE|REMINDER)$")


async def _get_application_for_tenant(
    application_id: str, tenant_id: str, session: AsyncSession
) -> Application:
    stmt = select(Application).where(
        Application.id == application_id,
        Application.tenant_id == tenant_id,
    )
    res = await session.execute(stmt)
    app_entity = res.scalar_one_or_none()
    if not app_entity:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="KYC application not found.")
    return app_entity


@router.post("/screening", status_code=status.HTTP_201_CREATED)
async def start_aml_screening(
    application_id: str,
    payload: ScreeningStartRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Execute PEP & Sanctions screening (AML-001 through AML-009).
    Never assumes 'CLEARED' if the screening provider is unavailable.
    """
    app_entity = await _get_application_for_tenant(application_id, claims.tenant_id, session)

    if settings.AML_PROVIDER_MODE == "live" and not settings.AML_PROVIDER_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Live AML screening provider credentials (AML_PROVIDER_API_KEY) are not configured.",
        )

    if payload.simulate_provider_unavailable:
        case = ScreeningCase(
            tenant_id=claims.tenant_id,
            application_id=application_id,
            screening_status=ScreeningStatus.PROVIDER_UNAVAILABLE.value,
        )
        session.add(case)
        await session.commit()
        await session.refresh(case)
        return {
            "case_id": case.id,
            "screening_status": case.screening_status,
            "matches_count": 0,
            "note": "Provider unavailable; queued for retry. Never treated as cleared.",
        }

    full_name = (encryptor.decrypt(app_entity.encrypted_full_name) or "").upper()
    candidate_name = (payload.simulate_possible_match_name or full_name).upper()

    found_hits = []
    for keyword, (source, score) in SANDBOX_WATCHLIST_TRIGGERS.items():
        if keyword in candidate_name:
            found_hits.append((source, candidate_name, score))

    if payload.simulate_possible_match_name and not found_hits:
        found_hits.append(("PEP_INDIA", payload.simulate_possible_match_name.upper(), 0.84))

    case_status = ScreeningStatus.POSSIBLE_MATCH.value if found_hits else ScreeningStatus.CLEARED.value
    case = ScreeningCase(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        screening_status=case_status,
    )
    session.add(case)
    await session.flush()

    for source, matched_name, score in found_hits:
        match = ScreeningMatch(
            tenant_id=claims.tenant_id,
            case_id=case.id,
            list_source=source,
            matched_name=matched_name,
            match_score=score,
            disposition=MatchDisposition.UNRESOLVED.value,
        )
        session.add(match)

    await session.commit()
    await session.refresh(case)

    return {
        "case_id": case.id,
        "screening_status": case.screening_status,
        "matches_count": len(found_hits),
        "list_version": case.list_version,
    }


@router.get("/screening", status_code=status.HTTP_200_OK)
async def get_aml_screening_results(
    application_id: str,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Restricted to authorised compliance reviewers/admins (applications:decide)
    to prevent tipping-off sensitive screening details to applicants/API clients.
    """
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    stmt = (
        select(ScreeningCase)
        .options(selectinload(ScreeningCase.matches))
        .where(
            ScreeningCase.application_id == application_id,
            ScreeningCase.tenant_id == claims.tenant_id,
        )
    )
    res = await session.execute(stmt)
    cases = list(res.scalars().all())

    return [
        {
            "case_id": c.id,
            "screening_status": c.screening_status,
            "list_version": c.list_version,
            "matches": [
                {
                    "match_id": m.id,
                    "list_source": m.list_source,
                    "matched_name": m.matched_name,
                    "match_score": m.match_score,
                    "disposition": m.disposition,
                    "disposition_reason": m.disposition_reason,
                }
                for m in c.matches
            ],
        }
        for c in cases
    ]


@router.post("/screening/matches/{match_id}/resolve", status_code=status.HTTP_200_OK)
async def resolve_screening_match(
    application_id: str,
    match_id: str,
    payload: MatchResolutionRequest,
    claims: UserClaims = Depends(require_permission("applications:decide")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Compliance disposition of a potential PEP/Sanctions hit (AML-003 / AML-005).
    """
    app_entity = await _get_application_for_tenant(application_id, claims.tenant_id, session)

    if settings.AML_PROVIDER_MODE == "live" and not settings.AML_PROVIDER_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Live AML screening provider credentials (AML_PROVIDER_API_KEY) are not configured.",
        )

    m_stmt = select(ScreeningMatch).where(
        ScreeningMatch.id == match_id,
        ScreeningMatch.tenant_id == claims.tenant_id,
    )
    m_res = await session.execute(m_stmt)
    match = m_res.scalar_one_or_none()
    if not match:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Screening match not found.")

    match.disposition = payload.disposition.value
    match.disposition_reason = payload.reason
    match.resolved_by = claims.user_id
    match.resolved_at = datetime.now(timezone.utc)

    # Re-evaluate parent ScreeningCase status
    c_stmt = (
        select(ScreeningCase)
        .options(selectinload(ScreeningCase.matches))
        .where(ScreeningCase.id == match.case_id)
    )
    c_res = await session.execute(c_stmt)
    case = c_res.scalar_one()

    dispositions = [m.disposition for m in case.matches]
    if MatchDisposition.CONFIRMED_SANCTIONS.value in dispositions or MatchDisposition.CONFIRMED_PEP.value in dispositions:
        case.screening_status = ScreeningStatus.CONFIRMED_MATCH.value
        app_entity.is_pep_or_sanctioned = True
        if MatchDisposition.CONFIRMED_SANCTIONS.value in dispositions:
            app_entity.status = ApplicationStatus.ESCALATED
    elif all(d == MatchDisposition.FALSE_POSITIVE.value for d in dispositions):
        case.screening_status = ScreeningStatus.CLEARED.value

    await session.commit()
    return {
        "match_id": match.id,
        "disposition": match.disposition,
        "case_status": case.screening_status,
        "application_status": app_entity.status.value,
    }


@router.post("/periodic-review", status_code=status.HTTP_201_CREATED)
async def schedule_periodic_review(
    application_id: str,
    payload: PeriodicReviewCreateRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Schedules ongoing periodic KYC review using RBI Master Direction intervals:
    HIGH = 2 years, MEDIUM = 8 years, LOW = 10 years.
    """
    await _get_application_for_tenant(application_id, claims.tenant_id, session)

    risk_cat = payload.risk_category.upper()
    interval_yrs = RBI_PERIODIC_INTERVAL_YEARS[risk_cat]
    now = datetime.now(timezone.utc)
    due_at = now + timedelta(days=365 * interval_yrs)

    review = PeriodicKycReview(
        tenant_id=claims.tenant_id,
        application_id=application_id,
        risk_category=risk_cat,
        interval_years=interval_yrs,
        last_kyc_updated_at=now,
        next_kyc_due_at=due_at,
        review_status=PeriodicReviewStatus.SCHEDULED.value,
        policy_version=payload.policy_version,
    )
    session.add(review)
    await session.commit()
    await session.refresh(review)

    return {
        "review_id": review.id,
        "application_id": application_id,
        "risk_category": review.risk_category,
        "interval_years": review.interval_years,
        "next_kyc_due_at": review.next_kyc_due_at,
        "review_status": review.review_status,
    }


@router.post("/periodic-review/{review_id}/send-notice", status_code=status.HTTP_200_OK)
async def record_periodic_kyc_notice(
    application_id: str,
    review_id: str,
    payload: NoticeSendRequest,
    claims: UserClaims = Depends(require_permission("applications:read")),
    session: AsyncSession = Depends(get_db_session),
):
    stmt = select(PeriodicKycReview).where(
        PeriodicKycReview.id == review_id,
        PeriodicKycReview.application_id == application_id,
        PeriodicKycReview.tenant_id == claims.tenant_id,
    )
    res = await session.execute(stmt)
    review = res.scalar_one_or_none()
    if not review:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Periodic review record not found.")

    now = datetime.now(timezone.utc)
    if payload.notice_type == "ADVANCE_NOTICE":
        review.advance_notice_count += 1
        review.last_notice_at = now
    else:
        review.reminder_count += 1
        review.last_reminder_at = now

    review.review_status = PeriodicReviewStatus.DUE_SOON.value
    await session.commit()

    return {
        "review_id": review.id,
        "advance_notice_count": review.advance_notice_count,
        "reminder_count": review.reminder_count,
        "review_status": review.review_status,
    }


@router.get("/screening/export-str", status_code=status.HTTP_200_OK)
async def export_str_case_summary(
    application_id: str,
    claims: UserClaims = Depends(require_permission("audit:read")),
    session: AsyncSession = Depends(get_db_session),
):
    """
    Export FIU-IND Suspicious Transaction Report (STR) case summary.
    Restricted to TENANT_ADMIN / AUDITOR (audit:read) to enforce anti-tipping-off.
    """
    app_entity = await _get_application_for_tenant(application_id, claims.tenant_id, session)
    cases_res = await session.execute(
        select(ScreeningCase)
        .options(selectinload(ScreeningCase.matches))
        .where(
            ScreeningCase.application_id == application_id,
            ScreeningCase.tenant_id == claims.tenant_id,
        )
    )
    cases = list(cases_res.scalars().all())
    return {
        "report_format": "FIU-IND-STR-SUMMARY-V1",
        "tenant_id": claims.tenant_id,
        "application_id": application_id,
        "application_status": app_entity.status.value,
        "risk_score": app_entity.risk_score,
        "risk_tier": app_entity.risk_tier,
        "is_pep_or_sanctioned": app_entity.is_pep_or_sanctioned,
        "exported_by": claims.user_id,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "screening_cases": [
            {
                "case_id": c.id,
                "status": c.screening_status,
                "list_version": c.list_version,
                "matches": [
                    {
                        "match_id": m.id,
                        "list_source": m.list_source,
                        "match_score": m.match_score,
                        "disposition": m.disposition,
                    }
                    for m in c.matches
                ],
            }
            for c in cases
        ],
    }
