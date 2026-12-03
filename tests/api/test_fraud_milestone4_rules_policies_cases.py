import uuid
import pytest
from httpx import ASGITransport, AsyncClient

from services.api.src.core.auth import auth_service
from services.api.src.main import app


@pytest.mark.asyncio
async def test_milestone4_versioned_rules_policies_decisions_and_cases():
    tenant_id = f"tenant_m4_{uuid.uuid4().hex[:8]}"
    other_tenant = f"tenant_m4_other_{uuid.uuid4().hex[:8]}"

    client_token = auth_service.create_jwt_token("m4-client", tenant_id, "API_CLIENT")
    admin_token = auth_service.create_jwt_token("m4-admin", tenant_id, "TENANT_ADMIN")
    other_token = auth_service.create_jwt_token("m4-other", other_tenant, "TENANT_ADMIN")

    client_headers = {"X-Tenant-ID": tenant_id, "Authorization": f"Bearer {client_token}"}
    admin_headers = {"X-Tenant-ID": tenant_id, "Authorization": f"Bearer {admin_token}"}
    other_headers = {"X-Tenant-ID": other_tenant, "Authorization": f"Bearer {other_token}"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Versioned rules: create (v1) -> update (v2) -> list versions
        rule_res = await ac.post(
            "/api/v1/fraud/rules",
            json={
                "rule_code": f"VEL_M4_{uuid.uuid4().hex[:4]}",
                "name": "M4 Velocity Rule",
                "rule_type": "VELOCITY",
                "threshold_config": {"max_frequency": 4, "max_amount_to_avg_ratio": 4.0},
                "risk_points": 30,
                "is_active": True,
            },
            headers=admin_headers,
        )
        assert rule_res.status_code == 201
        rule_data = rule_res.json()
        assert rule_data["version"] == 1
        rule_id = rule_data["id"]

        patch_res = await ac.patch(
            f"/api/v1/fraud/rules/{rule_id}",
            json={"risk_points": 40, "threshold_config": {"max_frequency": 3, "max_amount_to_avg_ratio": 3.5}},
            headers=admin_headers,
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["version"] == 2

        vers_res = await ac.get(f"/api/v1/fraud/rules/{rule_id}/versions", headers=admin_headers)
        assert vers_res.status_code == 200
        versions = vers_res.json()
        assert [v["version"] for v in versions] == [2, 1]

        # 2. Policy versions: invalid threshold rejected -> v1 active -> v2 supersedes v1
        bad_pol = await ac.post(
            "/api/v1/fraud/policies",
            json={"policy_version": "bad-v1", "review_threshold": 0.80, "decline_threshold": 0.50},
            headers=admin_headers,
        )
        assert bad_pol.status_code == 400

        pol1 = await ac.post(
            "/api/v1/fraud/policies",
            json={"policy_version": "pol-v1", "review_threshold": 0.30, "decline_threshold": 0.70, "is_active": True},
            headers=admin_headers,
        )
        assert pol1.status_code == 201

        pol2 = await ac.post(
            "/api/v1/fraud/policies",
            json={"policy_version": "pol-v2", "review_threshold": 0.25, "decline_threshold": 0.65, "is_active": True},
            headers=admin_headers,
        )
        assert pol2.status_code == 201

        pol_list = (await ac.get("/api/v1/fraud/policies", headers=admin_headers)).json()
        active_pols = [p for p in pol_list if p["is_active"]]
        assert len(active_pols) == 1
        assert active_pols[0]["policy_version"] == "pol-v2"

        # 3. Score transaction -> policy_version=pol-v2, decision_outcome=REVIEW/DECLINE, reasons & auto-opened case
        txn_id = f"TXN_M4_{uuid.uuid4().hex[:8]}"
        score_res = await ac.post(
            "/api/v1/fraud/score",
            json={
                "transaction_id": txn_id,
                "amount": 35000.0,
                "transaction_hour": 2,
                "transaction_frequency": 6,
                "is_new_device": True,
                "is_new_location": True,
                "failed_attempts": 2,
            },
            headers=client_headers,
        )
        assert score_res.status_code == 200
        score_data = score_res.json()
        assert score_data["policy_version"] == "pol-v2"
        assert score_data["decision_outcome"] in ("REVIEW", "DECLINE")
        assessment_id = score_data["assessment_id"]

        reasons_res = await ac.get(f"/api/v1/fraud/assessments/{assessment_id}/reasons", headers=admin_headers)
        assert reasons_res.status_code == 200
        reasons = reasons_res.json()
        reason_types = {r["reason_type"] for r in reasons}
        assert "ML_FACTOR" in reason_types
        assert "RULE_HIT" in reason_types

        # 4. Auto-opened case -> assign -> resolve -> FraudFeedback persisted
        cases_res = await ac.get("/api/v1/fraud/cases", headers=admin_headers)
        assert cases_res.status_code == 200
        matching_cases = [c for c in cases_res.json() if c["transaction_id"] == txn_id]
        assert len(matching_cases) == 1
        case_id = matching_cases[0]["id"]

        resolve_res = await ac.post(
            f"/api/v1/fraud/cases/{case_id}/resolve",
            json={"resolution_outcome": "CONFIRMED_FRAUD", "analyst_notes": "Confirmed fraud ring pattern in M4 test."},
            headers=admin_headers,
        )
        assert resolve_res.status_code == 200
        assert resolve_res.json()["status"] == "RESOLVED"

        fb_res = await ac.get("/api/v1/fraud/feedback", headers=admin_headers)
        assert fb_res.status_code == 200
        fb_rows = [f for f in fb_res.json() if f["transaction_id"] == txn_id]
        assert len(fb_rows) >= 1
        assert fb_rows[0]["verified_label"] == "CONFIRMED_FRAUD"
        assert fb_rows[0]["label_source"] == "CASE_RESOLUTION"

        # 5. Cross-tenant isolation check
        assert (await ac.get(f"/api/v1/fraud/rules/{rule_id}/versions", headers=other_headers)).json() == []
        assert (await ac.get("/api/v1/fraud/policies", headers=other_headers)).json() == []
        assert (await ac.get("/api/v1/fraud/feedback", headers=other_headers)).json() == []
        assert (await ac.get(f"/api/v1/fraud/cases/{case_id}", headers=other_headers)).status_code == 404
