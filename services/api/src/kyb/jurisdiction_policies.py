from typing import Dict, List
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from services.api.src.core.auth import UserClaims, require_permission


class JurisdictionPolicy(BaseModel):
    jurisdiction_code: str
    jurisdiction_name: str
    primary_frameworks: List[str]
    bo_ownership_threshold_pct: float
    mandatory_sanctions_lists: List[str]
    data_residency_region: str
    retention_years_post_closure: int
    periodic_review_years_high_risk: int
    human_review_required_for_ai_high_risk: bool = True
    consent_model: str


JURISDICTION_POLICIES: Dict[str, JurisdictionPolicy] = {
    "IN": JurisdictionPolicy(
        jurisdiction_code="IN",
        jurisdiction_name="India",
        primary_frameworks=["RBI KYC Master Direction 2016", "PMLA 2002", "DPDP Act 2023", "CERT-In 2022"],
        bo_ownership_threshold_pct=10.0,
        mandatory_sanctions_lists=["UAPA", "UNSC"],
        data_residency_region="ap-south-1",
        retention_years_post_closure=5,
        periodic_review_years_high_risk=2,
        consent_model="DPDP_EXPLICIT_ITEMIZED_NOTICE",
    ),
    "US": JurisdictionPolicy(
        jurisdiction_code="US",
        jurisdiction_name="United States",
        primary_frameworks=["BSA / FinCEN CIP", "FinCEN CDD Rule", "OFAC", "GLBA"],
        bo_ownership_threshold_pct=25.0,
        mandatory_sanctions_lists=["OFAC_SDN", "UNSC"],
        data_residency_region="us-east-1",
        retention_years_post_closure=5,
        periodic_review_years_high_risk=1,
        consent_model="GLBA_PRIVACY_NOTICE",
    ),
    "GB": JurisdictionPolicy(
        jurisdiction_code="GB",
        jurisdiction_name="United Kingdom",
        primary_frameworks=["MLR 2017", "FCA Handbook", "UK GDPR", "OFSI"],
        bo_ownership_threshold_pct=25.0,
        mandatory_sanctions_lists=["OFSI", "UNSC"],
        data_residency_region="eu-west-2",
        retention_years_post_closure=5,
        periodic_review_years_high_risk=1,
        consent_model="UK_GDPR_LEGAL_OBLIGATION_AND_NOTICE",
    ),
    "EU": JurisdictionPolicy(
        jurisdiction_code="EU",
        jurisdiction_name="European Union",
        primary_frameworks=["AMLD6 / AMLR", "GDPR", "eIDAS", "EU AI Act"],
        bo_ownership_threshold_pct=25.0,
        mandatory_sanctions_lists=["EU_CONSOLIDATED", "UNSC"],
        data_residency_region="eu-central-1",
        retention_years_post_closure=5,
        periodic_review_years_high_risk=1,
        consent_model="GDPR_ART6_LEGAL_OBLIGATION",
    ),
    "SG": JurisdictionPolicy(
        jurisdiction_code="SG",
        jurisdiction_name="Singapore",
        primary_frameworks=["MAS Notice 626", "PDPA", "MAS FEAT"],
        bo_ownership_threshold_pct=25.0,
        mandatory_sanctions_lists=["MAS_TFS", "UNSC"],
        data_residency_region="ap-southeast-1",
        retention_years_post_closure=5,
        periodic_review_years_high_risk=1,
        consent_model="PDPA_CONSENT_AND_PURPOSE_LIMITATION",
    ),
    "AE": JurisdictionPolicy(
        jurisdiction_code="AE",
        jurisdiction_name="United Arab Emirates",
        primary_frameworks=["CBUAE AML/CFT", "Cabinet Resolution 58", "UAE PDPL"],
        bo_ownership_threshold_pct=25.0,
        mandatory_sanctions_lists=["UAE_IECN", "UNSC"],
        data_residency_region="me-central-1",
        retention_years_post_closure=5,
        periodic_review_years_high_risk=1,
        consent_model="UAE_PDPL_EXPLICIT_CONSENT",
    ),
}


def get_jurisdiction_policy(code: str) -> JurisdictionPolicy:
    key = code.strip().upper()
    if key not in JURISDICTION_POLICIES:
        raise KeyError(f"Unsupported jurisdiction '{code}'")
    return JURISDICTION_POLICIES[key]


router = APIRouter(prefix="/policies", tags=["Global Jurisdiction Policies"])


@router.get("", response_model=List[JurisdictionPolicy])
async def list_jurisdiction_policies(
    claims: UserClaims = Depends(require_permission("applications:read")),
):
    return list(JURISDICTION_POLICIES.values())


@router.get("/{jurisdiction_code}", response_model=JurisdictionPolicy)
async def fetch_jurisdiction_policy(
    jurisdiction_code: str,
    claims: UserClaims = Depends(require_permission("applications:read")),
):
    try:
        return get_jurisdiction_policy(jurisdiction_code)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Jurisdiction policy '{jurisdiction_code}' not found.",
        )
