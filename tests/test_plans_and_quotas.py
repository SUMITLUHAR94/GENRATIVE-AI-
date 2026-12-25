"""Tests for Free vs. Exam Pass vs. Pro plans, daily quotas, /pricing, and RBAC /api/admin/set-plan."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from services.auth_service import VerifiedFirebaseUser
from tests.test_web_app import _make_test_client


def test_pricing_page_and_plan_ui(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)

    res = client.get("/pricing")
    assert res.status_code == 200
    assert "Free Student" in res.text
    assert "Exam Week Pass" in res.text
    assert "Pro Student" in res.text
    assert "/refund" in res.text

    assert "/pricing" in client.get("/sitemap.xml").text

    home = client.get("/").text
    assert 'id="settingsPlanCard"' in home
    assert 'id="pricingModal"' in home
    assert 'href="/pricing"' in home


def test_daily_quota_enforcement_workspace_isolation_and_admin_upgrade(tmp_path: Path):
    client, gemini_svc = _make_test_client(tmp_path)
    gemini_svc.is_configured.return_value = False

    user_a = VerifiedFirebaseUser(uid="quota-a", email="a@example.com", name="A", role="student")
    user_b = VerifiedFirebaseUser(uid="quota-b", email="b@example.com", name="B", role="student")
    admin = VerifiedFirebaseUser(uid="quota-admin", email="admin@example.com", name="Admin", role="admin")

    def fake_verify(token: str):
        return {"ta": user_a, "tb": user_b, "tadmin": admin}.get(token)

    with patch("app.verify_firebase_id_token", side_effect=fake_verify):
        ha = {"Authorization": "Bearer ta"}
        hb = {"Authorization": "Bearer tb"}
        hadmin = {"Authorization": "Bearer tadmin"}

        # Free plan has 3 AI schedules / day
        plan_a = client.get("/api/plan", headers=ha).json()
        assert plan_a["plan"] == "free"
        assert plan_a["limits"]["schedules"] == 3

        payload = {"wake_time": "06:30", "sleep_time": "23:00", "study_hours": 4, "subjects": "Math"}
        for i in range(3):
            ok = client.post("/api/schedules/generate", headers=ha, json=payload)
            assert ok.status_code == 200, f"Attempt {i+1} failed: {ok.text}"

        # 4th call on Free hits 429 with upgrade_required
        blocked = client.post("/api/schedules/generate", headers=ha, json=payload)
        assert blocked.status_code == 429
        assert blocked.json()["upgrade_required"] is True

        # User B is completely unaffected
        assert client.post("/api/schedules/generate", headers=hb, json=payload).status_code == 200

        # Student cannot call /api/admin/set-plan
        assert client.post("/api/admin/set-plan", headers=ha, json={"plan": "pro"}).status_code == 403

        # Admin upgrades User A's workspace to Pro
        ws_a = client.get("/api/discover/threads", headers=ha).json()["workspace_id"]
        upgraded = client.post(
            "/api/admin/set-plan",
            headers=hadmin,
            json={"workspace_id": ws_a, "plan": "pro", "duration_days": 30},
        )
        assert upgraded.status_code == 200
        assert upgraded.json()["plan"] == "pro"

        # Now User A can generate schedules again!
        after = client.post("/api/schedules/generate", headers=ha, json=payload)
        assert after.status_code == 200
