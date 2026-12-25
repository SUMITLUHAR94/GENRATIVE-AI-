"""Tests for Firebase ID token verification, SDA Access IDs, multi-provider AI, and Settings UI."""

from __future__ import annotations

import base64
import datetime
import json
import re
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from starlette.testclient import TestClient

import app as app_module
from services.auth_service import verify_firebase_id_token, workspace_id_for_uid
from services.gemini_service import GeminiService, request_ai_config


def _make_test_cert_and_key():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-firebase")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")
    return key, pem


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign_jwt(private_key, payload: dict, kid: str = "test-kid") -> str:
    header = {"alg": "RS256", "kid": kid, "typ": "JWT"}
    h = _b64url(json.dumps(header).encode("utf-8"))
    p = _b64url(json.dumps(payload).encode("utf-8"))
    sig = private_key.sign(f"{h}.{p}".encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    return f"{h}.{p}.{_b64url(sig)}"


def test_verify_firebase_id_token_valid_and_invalid():
    key, pem = _make_test_cert_and_key()
    other_key, _ = _make_test_cert_and_key()
    now = int(time.time())
    certs = {"test-kid": pem}

    valid_payload = {
        "aud": "innate-zoo-f4flp",
        "iss": "https://securetoken.google.com/innate-zoo-f4flp",
        "sub": "firebase-uid-12345",
        "email": "student@example.com",
        "name": "Dev Student",
        "iat": now - 10,
        "exp": now + 3600,
        "auth_time": now - 10,
        "firebase": {"sign_in_provider": "google.com"},
    }
    tok = _sign_jwt(key, valid_payload)
    user = verify_firebase_id_token(tok, project_id="innate-zoo-f4flp", certs_override=certs)
    assert user is not None
    assert user.uid == "firebase-uid-12345"
    assert user.email == "student@example.com"
    assert user.sign_in_provider == "google"

    # Expired token rejected
    expired = dict(valid_payload, exp=now - 120)
    assert verify_firebase_id_token(_sign_jwt(key, expired), project_id="innate-zoo-f4flp", certs_override=certs) is None

    # Wrong audience rejected
    wrong_aud = dict(valid_payload, aud="other-project")
    assert verify_firebase_id_token(_sign_jwt(key, wrong_aud), project_id="innate-zoo-f4flp", certs_override=certs) is None

    # Forged signature rejected
    forged = _sign_jwt(other_key, valid_payload)
    assert verify_firebase_id_token(forged, project_id="innate-zoo-f4flp", certs_override=certs) is None


def test_account_profile_auto_issues_and_rotates_sda_access_id(tmp_path: Path):
    services = app_module.build_services(
        db_path=tmp_path / "test.db",
        chroma_dir=tmp_path / "chroma",
    )
    key, pem = _make_test_cert_and_key()
    now = int(time.time())
    tok = _sign_jwt(
        key,
        {
            "aud": "innate-zoo-f4flp",
            "iss": "https://securetoken.google.com/innate-zoo-f4flp",
            "sub": "uid-alpha",
            "email": "alpha@example.com",
            "name": "Alpha",
            "iat": now - 5,
            "exp": now + 3600,
            "firebase": {"sign_in_provider": "google.com"},
        },
    )

    test_app = app_module.create_app(services=services)
    client = TestClient(test_app)

    # Unauthenticated account endpoint returns 401
    assert client.get("/api/account/profile").status_code == 401

    with patch("app.verify_firebase_id_token") as mock_verify:
        mock_verify.side_effect = lambda t: verify_firebase_id_token(
            t, project_id="innate-zoo-f4flp", certs_override={"test-kid": pem}
        )
        res = client.post(
            "/api/account/profile",
            headers={"Authorization": f"Bearer {tok}"},
            json={"display_name": "Alpha Student"},
        )
        assert res.status_code == 200
        acct = res.json()["account"]
        assert acct["uid"] == "uid-alpha"
        assert acct["sda_access_id"].startswith("sda_")
        first_id = acct["sda_access_id"]

        # Calling again preserves the same SDA Access ID
        res2 = client.get("/api/account/profile", headers={"Authorization": f"Bearer {tok}"})
        assert res2.status_code == 200
        assert res2.json()["account"]["sda_access_id"] == first_id

        # Rotate issues a new SDA Access ID
        res3 = client.post("/api/account/rotate-access-id", headers={"Authorization": f"Bearer {tok}"})
        assert res3.status_code == 200
        rotated = res3.json()["account"]["sda_access_id"]
        assert rotated.startswith("sda_") and rotated != first_id

        # Workspace ID mapping is deterministic and distinct from raw UID
        assert workspace_id_for_uid("uid-alpha").startswith("u_")
        assert len(workspace_id_for_uid("uid-alpha")) == 32


def test_multi_provider_groq_routing_does_not_leak():
    svc = GeminiService()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"choices": [{"message": {"content": "OK"}}]}

    with patch("services.gemini_service.httpx.post", return_value=mock_resp) as mock_post:
        with request_ai_config(provider="groq", api_key="gsk_test_key_1234567890", model="llama-3.1-8b-instant"):
            ok, msg = svc.test_connection()
            assert ok is True
            assert "Groq" in msg
            called_url = mock_post.call_args[0][0]
            assert "api.groq.com/openai/v1/chat/completions" in called_url
            assert mock_post.call_args[1]["json"]["model"] == "llama-3.1-8b-instant"

    # Outside request context, key must NOT leak onto shared service instance
    assert svc.active_provider != "groq"


def test_settings_view_has_no_api_key_input_and_modals_exist():
    html = Path("study.html").read_text(encoding="utf-8")
    m = re.search(r'<section class="sb-view[^"]*" data-view="Settings">([\s\S]*?)</section>', html)
    assert m is not None
    settings_html = m.group(1)
    assert 'type="password"' not in settings_html
    assert "settingsGeminiKeyInput" not in settings_html
    assert "Account &amp; Sync" in settings_html
    assert 'id="authModal"' in html
    assert 'id="freeAiModal"' not in html
    assert "Connect Free AI" not in html
    assert "freeAiKeyInput" not in html
    assert "openFreeAiModalBtn" not in html
    assert ".min-w-0" in html
    assert "grid-template-columns: auto minmax(0, 1fr) auto;" in html
    assert "Continue with Google" in html
    assert "Phone OTP" not in html
    assert "authEmailPane" not in html
    assert "SDA AI" in html
    for pal in ("ember", "oxford", "botanical", "indigo", "sepia"):
        assert f'data-palette="{pal}"' in settings_html
    for lay in ("classic", "bento", "split"):
        assert f'data-layout="{lay}"' in settings_html
    assert 'id="bentoTopNav"' in html
    assert 'id="splitReaderPane"' in html
    assert "setThemeColors" in html


def test_pwa_and_seo_endpoints(tmp_path: Path):
    services = app_module.build_services(
        db_path=tmp_path / "pwa.db",
        chroma_dir=tmp_path / "chroma",
    )
    client = TestClient(app_module.create_app(services=services))

    m = client.get("/manifest.json")
    assert m.status_code == 200
    assert m.json()["short_name"] == "SDA AI"
    assert m.json()["display"] == "standalone"

    sw = client.get("/sw.js")
    assert sw.status_code == 200
    assert "serviceWorker" not in sw.text and "fetch" in sw.text

    icon = client.get("/static/icon-192.png")
    assert icon.status_code == 200 and icon.headers["content-type"].startswith("image/png")

    # Allowlist blocks arbitrary files
    assert client.get("/static/app.py").status_code == 404

    rob = client.get("/robots.txt")
    assert rob.status_code == 200 and "https://sda-kd.cloud.run/sitemap.xml" in rob.text

    sm = client.get("/sitemap.xml")
    assert sm.status_code == 200 and "<loc>https://sda-kd.cloud.run/</loc>" in sm.text

    page = client.get("/")
    assert 'rel="manifest" href="/manifest.json"' in page.text
    assert 'rel="canonical" href="https://sda-kd.cloud.run/"' in page.text
    assert 'id="pwaInstallModal"' in page.text
    assert 'id="dashDownloadAppBtn"' in page.text
    assert 'id="pwaDownloadApkBtn"' in page.text
    assert "v1.0.0" in page.text
    assert 'id="pwaOpenChromeBtn"' not in page.text
    assert 'id="pwaNativeInstallBtn"' not in page.text
    assert 'id="mobileBottomNav"' in page.text
    assert 'id="mobileBottomAccountBtn"' in page.text
    for tab_label in ("Home", "Discover", "Schedule", "Quiz", "Tutor", "Account"):
        assert f">{tab_label}<" in page.text
    assert 'xhr.setRequestHeader("Authorization"' in page.text
    assert "pdfHeaders = await buildAuthHeaders" in page.text
    assert "voiceHeaders = await buildAuthHeaders" in page.text
    assert m.json().get("id") == "/"
    assert m.json().get("prefer_related_applications") is False

    dal = client.get("/.well-known/assetlinks.json")
    assert dal.status_code == 200
    assert dal.json()[0]["target"]["package_name"] == "run.cloud.sda_kd.app"

    assert 'id="pwaDownloadApkBtn"' in page.text
    assert 'href="/download/apk"' in page.text
    apk = client.get("/download/apk")
    assert apk.status_code == 200
    assert apk.headers["content-type"] == "application/vnd.android.package-archive"
    assert apk.content.startswith(b"PK\x03\x04")
    assert len(apk.content) > 100_000

    auth_bridge = client.get("/app-auth")
    assert auth_bridge.status_code == 200
    assert "sdaai://auth" in auth_bridge.text
    assert "cfgData?.config?.firebase" in auth_bridge.text
    assert "__sdaCompleteNativeGoogleAuth" in page.text
    assert "saveBlobDownload" in page.text


def test_signed_in_upload_matches_summary_and_delete_workspace(tmp_path: Path):
    services = app_module.build_services(
        db_path=tmp_path / "ws_auth.db",
        chroma_dir=tmp_path / "chroma",
    )
    key, pem = _make_test_cert_and_key()
    now = int(time.time())
    tok = _sign_jwt(
        key,
        {
            "aud": "innate-zoo-f4flp",
            "iss": "https://securetoken.google.com/innate-zoo-f4flp",
            "sub": "uid-upload-tester",
            "email": "tester@example.com",
            "name": "Tester",
            "iat": now - 5,
            "exp": now + 3600,
            "firebase": {"sign_in_provider": "google.com"},
        },
    )
    client = TestClient(app_module.create_app(services=services))
    auth_hdr = {"Authorization": f"Bearer {tok}"}

    with patch("app.verify_firebase_id_token") as mock_verify:
        mock_verify.side_effect = lambda t: verify_firebase_id_token(
            t, project_id="innate-zoo-f4flp", certs_override={"test-kid": pem}
        )
        # Upload as signed-in user
        up = client.post(
            "/api/documents/upload",
            headers=auth_hdr,
            files={"files": ("notes.txt", b"Newton first law states an object remains at rest unless acted upon by an external force.", "text/plain")},
        )
        assert up.status_code == 200
        doc_id = up.json()["uploaded"][0]["id"]

        # Summary & Quiz return 400 for missing key (NOT 'Selected document was not found.' and NOT 500)
        with patch("services.gemini_service.get_inbuilt_ai_provider", return_value=("", "", "")):
            s = client.post("/api/summary", headers=auth_hdr, json={"document_id": doc_id})
            assert s.status_code == 400
            assert "not found" not in s.json()["error"].lower()

            q = client.post("/api/quiz/generate", headers=auth_hdr, json={"document_id": doc_id, "num_questions": 5})
            assert q.status_code == 400
            assert "not found" not in q.json()["error"].lower()

        # Chunks accessible in same signed-in workspace
        ch = client.get(f"/api/documents/{doc_id}/chunks", headers=auth_hdr)
        assert ch.status_code == 200

        # Delete succeeds in same signed-in workspace
        dl = client.delete(f"/api/documents/{doc_id}", headers=auth_hdr)
        assert dl.status_code == 200
        assert dl.json()["deleted"] is True


