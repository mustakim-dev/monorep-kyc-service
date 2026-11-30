import os
import pytest
from httpx import AsyncClient, ASGITransport

from services.api.src.main import app
from services.api.src.core.auth import auth_service
from services.api.src.kyb.jurisdiction_policies import get_jurisdiction_policy, JURISDICTION_POLICIES


def test_aws_terraform_iac_files_present():
    for fname in ["main.tf", "variables.tf", "outputs.tf"]:
        path = os.path.join("infra", "aws", fname)
        assert os.path.exists(path), f"Missing {path}"


def test_global_jurisdiction_policies_differ_by_country():
    assert set(JURISDICTION_POLICIES.keys()) == {"IN", "US", "GB", "EU", "SG", "AE"}
    india = get_jurisdiction_policy("IN")
    us = get_jurisdiction_policy("US")
    eu = get_jurisdiction_policy("EU")

    assert india.bo_ownership_threshold_pct == 10.0
    assert india.data_residency_region == "ap-south-1"
    assert us.bo_ownership_threshold_pct == 25.0
    assert "OFAC_SDN" in us.mandatory_sanctions_lists
    assert eu.data_residency_region == "eu-central-1"
    assert india.human_review_required_for_ai_high_risk is True


@pytest.mark.asyncio
async def test_jurisdiction_policies_api_endpoints():
    token = auth_service.create_jwt_token("user-1", "tenant_global", "API_CLIENT")
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-ID": "tenant_global"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        res_all = await ac.get("/api/v1/policies", headers=headers)
        assert res_all.status_code == 200
        assert len(res_all.json()) == 6

        res_in = await ac.get("/api/v1/policies/IN", headers=headers)
        assert res_in.status_code == 200
        assert res_in.json()["bo_ownership_threshold_pct"] == 10.0

        res_404 = await ac.get("/api/v1/policies/ZZ", headers=headers)
        assert res_404.status_code == 404
