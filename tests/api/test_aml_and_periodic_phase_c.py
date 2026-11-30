import pytest
from httpx import AsyncClient, ASGITransport
from services.api.src.main import app
from services.api.src.core.auth import auth_service


@pytest.mark.asyncio
async def test_aml_screening_dispositions_and_anti_tipping_off():
    client_token = auth_service.create_jwt_token("aml-client-01", "tenant_fintech_alpha", "API_CLIENT")
    reviewer_token = auth_service.create_jwt_token("aml-reviewer-01", "tenant_fintech_alpha", "REVIEWER")
    headers_client = {"X-Tenant-ID": "tenant_fintech_alpha", "Authorization": f"Bearer {client_token}"}
    headers_rev = {"X-Tenant-ID": "tenant_fintech_alpha", "Authorization": f"Bearer {reviewer_token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Create clean individual application
        app_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL",
            "full_name": "KAVITA DESAI",
            "dob": "1991-03-14",
            "tax_id": "ABCDE1234F",
        }, headers=headers_client)
        assert app_res.status_code == 201
        app_id = app_res.json()["id"]

        # 2. AML-001: Clean screening
        clean_res = await ac.post(f"/api/v1/kyc/{app_id}/screening", json={}, headers=headers_client)
        assert clean_res.status_code == 201
        assert clean_res.json()["screening_status"] == "CLEARED"

        # 3. AML-009: Provider unavailable -> never assumes CLEARED
        unavail_res = await ac.post(f"/api/v1/kyc/{app_id}/screening", json={
            "simulate_provider_unavailable": True,
        }, headers=headers_client)
        assert unavail_res.status_code == 201
        assert unavail_res.json()["screening_status"] == "PROVIDER_UNAVAILABLE"

        # 4. AML-002 / AML-005: Possible match -> Reviewer resolves as FALSE_POSITIVE -> CLEARED
        hit_res = await ac.post(f"/api/v1/kyc/{app_id}/screening", json={
            "simulate_possible_match_name": "KAVITA DESAI PEP_MINISTER",
        }, headers=headers_client)
        assert hit_res.status_code == 201
        assert hit_res.json()["screening_status"] == "POSSIBLE_MATCH"
        assert hit_res.json()["matches_count"] == 1

        # Anti-tipping-off: API_CLIENT cannot view internal screening matches (403)
        tipping_check = await ac.get(f"/api/v1/kyc/{app_id}/screening", headers=headers_client)
        assert tipping_check.status_code == 403

        # Reviewer retrieves matches & marks FALSE_POSITIVE
        rev_cases = await ac.get(f"/api/v1/kyc/{app_id}/screening", headers=headers_rev)
        assert rev_cases.status_code == 200
        possible_case = [c for c in rev_cases.json() if c["screening_status"] == "POSSIBLE_MATCH"][0]
        match_id = possible_case["matches"][0]["match_id"]

        resolve_fp = await ac.post(f"/api/v1/kyc/{app_id}/screening/matches/{match_id}/resolve", json={
            "disposition": "FALSE_POSITIVE",
            "reason": "Verified DOB and father name do not match PEP watchlist entry.",
        }, headers=headers_rev)
        assert resolve_fp.status_code == 200
        assert resolve_fp.json()["case_status"] == "CLEARED"

        # 5. AML-003: Confirmed sanctions match escalates application
        sanc_res = await ac.post(f"/api/v1/kyc/{app_id}/screening", json={
            "simulate_possible_match_name": "DAWOOD TEST",
        }, headers=headers_client)
        assert sanc_res.json()["screening_status"] == "POSSIBLE_MATCH"
        rev_cases_2 = await ac.get(f"/api/v1/kyc/{app_id}/screening", headers=headers_rev)
        sanc_match_id = [c for c in rev_cases_2.json() if c["screening_status"] == "POSSIBLE_MATCH"][0]["matches"][0]["match_id"]

        resolve_sanc = await ac.post(f"/api/v1/kyc/{app_id}/screening/matches/{sanc_match_id}/resolve", json={
            "disposition": "CONFIRMED_SANCTIONS",
            "reason": "Confirmed UAPA sanctions list hit; escalating to Principal Officer.",
        }, headers=headers_rev)
        assert resolve_sanc.status_code == 200
        assert resolve_sanc.json()["case_status"] == "CONFIRMED_MATCH"
        assert resolve_sanc.json()["application_status"] == "ESCALATED"


@pytest.mark.asyncio
async def test_rbi_periodic_kyc_intervals_and_notices():
    token = auth_service.create_jwt_token("per-user-01", "tenant_fintech_alpha", "API_CLIENT")
    headers = {"X-Tenant-ID": "tenant_fintech_alpha", "Authorization": f"Bearer {token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        app_res = await ac.post("/api/v1/applications", json={
            "customer_type": "INDIVIDUAL",
            "full_name": "SURESH PATEL",
            "dob": "1985-11-01",
            "tax_id": "ABCDE1234F",
        }, headers=headers)
        app_id = app_res.json()["id"]

        for risk_cat, expected_yrs in [("HIGH", 2), ("MEDIUM", 8), ("LOW", 10)]:
            p_res = await ac.post(f"/api/v1/kyc/{app_id}/periodic-review", json={
                "risk_category": risk_cat,
            }, headers=headers)
            assert p_res.status_code == 201
            assert p_res.json()["interval_years"] == expected_yrs

        review_id = p_res.json()["review_id"]
        n1 = await ac.post(f"/api/v1/kyc/{app_id}/periodic-review/{review_id}/send-notice", json={
            "notice_type": "ADVANCE_NOTICE",
        }, headers=headers)
        assert n1.status_code == 200
        assert n1.json()["advance_notice_count"] == 1

        n2 = await ac.post(f"/api/v1/kyc/{app_id}/periodic-review/{review_id}/send-notice", json={
            "notice_type": "REMINDER",
        }, headers=headers)
        assert n2.status_code == 200
        assert n2.json()["reminder_count"] == 1
        assert n2.json()["review_status"] == "DUE_SOON"
