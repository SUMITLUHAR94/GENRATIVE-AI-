"""Tests for Study Schedule (3 AI options + reminders + isolation), simplified APK modal, single-play splash, and Dashboard Upload."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from services.auth_service import VerifiedFirebaseUser
from services.schedule_service import build_fallback_schedules, normalize_profile
from tests.test_web_app import _make_test_client


def test_schedule_fallback_produces_three_distinct_conflict_free_options():
    profile = normalize_profile(
        {
            "wake_time": "06:30",
            "sleep_time": "23:00",
            "has_college": True,
            "college_start": "09:00",
            "college_end": "15:00",
            "study_hours": 4,
            "subjects": "Physics, Maths, Chemistry",
            "other_commitments": "Tuition 16:30",
        }
    )
    opts = build_fallback_schedules(profile)
    assert len(opts) == 3
    assert len({o["title"] for o in opts}) == 3
    for opt in opts:
        assert any(b["type"] == "college" for b in opt["blocks"])
        assert any(b["type"] == "study" for b in opt["blocks"])
        assert any(b["type"] == "other" for b in opt["blocks"])


def test_api_schedules_generate_save_activate_and_user_isolation(tmp_path: Path):
    client, gemini_svc = _make_test_client(tmp_path)
    gemini_svc.is_configured.return_value = False

    gen = client.post(
        "/api/schedules/generate",
        json={
            "wake_time": "06:00",
            "sleep_time": "22:30",
            "college_start": "09:00",
            "college_end": "14:30",
            "study_hours": 3.5,
            "subjects": "Biology, Chemistry",
            "goal": "NEET",
        },
    )
    assert gen.status_code == 200
    data = gen.json()
    assert len(data["options"]) == 3
    assert data["source"] == "smart_template"

    chosen = data["options"][0]
    user_a = VerifiedFirebaseUser(uid="uid-sched-a", email="a@example.com", name="A")
    user_b = VerifiedFirebaseUser(uid="uid-sched-b", email="b@example.com", name="B")

    with patch("app.verify_firebase_id_token", side_effect=lambda t: user_a if t == "ta" else (user_b if t == "tb" else None)):
        ha = {"Authorization": "Bearer ta"}
        hb = {"Authorization": "Bearer tb"}

        saved = client.post(
            "/api/schedules",
            headers=ha,
            json={
                "title": chosen["title"],
                "strategy": chosen["strategy"],
                "profile": data["profile"],
                "blocks": chosen["blocks"],
                "is_active": True,
                "reminders_enabled": True,
                "reminder_lead_min": 10,
            },
        )
        assert saved.status_code == 201
        sid = saved.json()["schedule"]["id"]
        assert saved.json()["schedule"]["reminder_lead_min"] == 10

        # Alice sees it; Bob does NOT
        assert len(client.get("/api/schedules", headers=ha).json()["schedules"]) == 1
        assert client.get("/api/schedules", headers=hb).json()["schedules"] == []
        assert client.delete(f"/api/schedules/{sid}", headers=hb).status_code == 404

        # Toggle reminders off
        patched = client.patch(f"/api/schedules/{sid}", headers=ha, json={"reminders_enabled": False})
        assert patched.status_code == 200
        assert patched.json()["schedule"]["reminders_enabled"] is False

        assert client.delete(f"/api/schedules/{sid}", headers=ha).status_code == 200
        assert client.get("/api/schedules", headers=ha).json()["schedules"] == []


def test_simplified_download_modal_single_splash_and_integrated_sections(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)

    for route in ("/", "/index.html", "/study.html"):
        res = client.get(route)
        assert res.status_code == 200
        html = res.text

        # Simplified v1.0.0 APK-only download modal
        assert "v1.0.0" in html
        assert "Instant Install (No APK Needed)" not in html
        assert 'id="pwaManualGuide"' not in html
        assert 'id="pwaNativeInstallBtn"' not in html
        assert "saveBlobToUserDevice" in html
        assert "syncScheduleReminders" in html
        assert 'id="perfHistoryMobile"' in html
        assert "sda-perf-table" in html

        # Single-play entry splash flag
        assert "sda_entry_played_v1" in html

        # Integrated Discover + Study Schedule + Upload moved inside Dashboard
        assert 'data-view="Discover"' in html
        assert 'data-view="Study Schedule"' in html
        assert 'data-view="Upload Notes"' not in html
        assert 'id="dashUploadCard"' in html
        assert 'id="uploadDropzone"' in html

    boot = client.get("/api/bootstrap").json()
    nav = boot["config"]["nav_pages"]
    assert "Discover" in nav
    assert "Study Schedule" in nav
    assert "Upload Notes" not in nav


def test_memory_based_language_recommendations_and_settings(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)

    # Save a Gujarati + Spanish memory
    client.post("/api/memories", json={"category": "language", "title": "Native Language", "content": "હું ગુજરાતીમાં ભણું છું"})
    client.post("/api/memories", json={"category": "language", "title": "Second Language", "content": "Also learning Spanish"})

    mem_resp = client.get("/api/memories").json()
    recs = mem_resp["recommended_languages"]
    assert 3 <= len(recs) <= 4
    codes = [r["code"] for r in recs]
    assert "gu" in codes and "es" in codes
    assert any(r["from_memory"] for r in recs)

    saved = client.post("/api/settings", json={"preferred_language": "gu"})
    assert saved.status_code == 200
    assert saved.json()["preferences"]["preferred_language"] == "gu"

    html = client.get("/").text
    assert 'id="settingsLanguageCard"' in html
    assert "SDA_I18N" in html


def test_branded_gujarati_pdf_uses_noto_fonts_and_logo():
    import io
    from pypdf import PdfReader
    from utils.pdf_exporter import build_summary_pdf

    assert Path("assets/fonts/NotoSansGujarati-Regular.ttf").exists()
    assert Path("assets/fonts/NotoSansDevanagari-Regular.ttf").exists()
    assert Path("assets/fonts/NotoSans-Regular.ttf").exists()

    gu_pdf = build_summary_pdf(
        content="# Summary Overview (સારાંશાવલોકન)\n\n- **સાંસ્કૃતિક વારસો**: ભારતની કળા અને પરંપરાઓ.",
        document_name="Std-10_Social_Science_GujaratiMedium.pdf",
        summary_type="Medium Summary",
        difficulty="Intermediate",
    )
    assert gu_pdf.startswith(b"%PDF-")
    assert len(gu_pdf) > 25000
    assert len(PdfReader(io.BytesIO(gu_pdf)).pages) == 1


def test_pdf_summary_language_matching_ignores_casual_english_prompt():
    from utils.prompts import (
        build_summary_prompt,
        detect_document_language_hint,
        infer_requested_output_language,
    )

    # First 7k chars are English cover/metadata, body is Gujarati -> must still detect Gujarati!
    mixed_gu_pdf = ("Cover Page Std 10 Social Science Index Table " * 200) + " ભારતનો સાંસ્કૃતિક વારસો અને ઐતિહાસિક સ્થળો વિશે સમજૂતી. " * 20
    assert detect_document_language_hint(mixed_gu_pdf) == "Gujarati"

    # Casual English instructions must NOT override uploaded PDF language
    assert infer_requested_output_language("short exam summary with bullet points") == ""
    assert infer_requested_output_language("do not write in English") == ""
    assert infer_requested_output_language("give english grammar notes without English headings") == ""
    # Explicit translation requests DO override
    assert infer_requested_output_language("translate this summary to English") == "English"
    assert infer_requested_output_language("answer in English please") == "English"

    gu_prompt = build_summary_prompt(
        document_name="Std-10_Social_Science_GujaratiMedium.pdf",
        notes_content="ભારતનો સાંસ્કૃતિક વારસો અત્યંત સમૃદ્ધ છે અને તેમાં વિવિધ કળાઓનો સમાવેશ થાય છે.",
        summary_type="Short Summary",
        difficulty="Intermediate",
        user_prompt="short exam summary with important points",
    )
    assert "MANDATORY OUTPUT LANGUAGE RULE" in gu_prompt
    assert "Gujarati" in gu_prompt
    assert "FINAL LANGUAGE CHECK:" in gu_prompt
    assert "Do NOT write English headings" in gu_prompt

    mr_prompt = build_summary_prompt(
        document_name="Marathi_Notes.pdf",
        notes_content="भारताचा सांस्कृतिक वारसा अत्यंत समृद्ध आहे आणि त्यात विविध कला आहेत.",
        summary_type="Medium Summary",
        difficulty="Intermediate",
        user_prompt="bullet points summary",
    )
    assert "Devanagari" in mr_prompt
    assert "Marathi" in mr_prompt


def test_discover_gemini_ui_and_schedule_persistence_hooks():
    html = Path("study.html").read_text(encoding="utf-8")
    # Schedule persistence + cold restart rehydration hooks
    assert "sda_schedules_v1:" in html
    assert "rehydrateServerSchedules" in html
    assert "saveLocalSchedules" in html
    assert "hydrateScheduleProfileForm" in html
    assert "persistActiveSchedulePatch" in html

    # Gemini Discover UI + Ember Compass animated background hooks
    assert 'id="discStage"' in html
    assert "sda-disc-bg" in html
    assert "sda-disc-orbit" in html
    assert "sda-disc-spark" in html
    assert "sda-disc-composer" in html
    assert "sda-disc-spark-btn" in html
    assert "prefers-reduced-motion: reduce" in html

    # Preserve all required Discover IDs
    for req_id in (
        "discSearchForm",
        "discSearchInput",
        "discMicBtn",
        "discSuggestBox",
        "discModeTabs",
        "discNewThreadBtn",
        "discResultsMeta",
        "discOverviewSlot",
        "discSourcesSlot",
        "discChatCard",
        "discChatThread",
        "discClearChatBtn",
        "discFollowupForm",
        "discChatInput",
        "discThreadsList",
    ):
        assert f'id="{req_id}"' in html

    # Service worker bumped
    assert 'sda-shell-v20' in Path("static/sw.js").read_text(encoding="utf-8")
    # Android cookie flush on stop + versionCode 11
    main_java = Path("android-app/app/src/main/java/run/cloud/sda_kd/app/MainActivity.java").read_text(encoding="utf-8")
    assert "protected void onStop()" in main_java
    manifest = Path("android-app/app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    assert 'android:versionCode="11"' in manifest
    assert 'android:versionName="1.0.0"' in manifest
