"""Integration and unit tests covering the 31-item production hardening audit."""

from __future__ import annotations

import gzip
import json
import logging
import sqlite3
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from app import _cache, _rate_limiter
from database.db import DatabaseManager
from scripts.backup_sqlite import backup_sqlite_db
from services.auth_service import VerifiedFirebaseUser, has_role, resolve_role_for_email
from services.reliability import (
    CircuitBreaker,
    JsonLogFormatter,
    SlidingWindowRateLimiter,
    redact_secrets,
)
from tests.test_web_app import _make_test_client


def _reset_runtime_state() -> None:
    _cache.delete_prefix("")
    _rate_limiter._buckets.clear()


def test_healthz_readyz_and_security_headers(tmp_path: Path):
    _reset_runtime_state()
    client, _ = _make_test_client(tmp_path)

    hz = client.get("/healthz")
    assert hz.status_code == 200
    assert hz.json()["status"] == "ok"
    assert hz.headers.get("x-content-type-options") == "nosniff"
    assert hz.headers.get("x-frame-options") == "DENY"
    assert hz.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
    assert hz.headers.get("x-request-id")
    assert hz.headers.get("traceparent", "").startswith("00-")

    rz = client.get("/readyz")
    assert rz.status_code == 200
    assert rz.json()["status"] == "ready"
    assert rz.json()["cache_backend"] in ("memory", "redis")

    api_resp = client.get("/api/documents")
    assert "no-store" in api_resp.headers.get("cache-control", "")


def test_gzip_compression_and_webp_asset(tmp_path: Path):
    _reset_runtime_state()
    client, _ = _make_test_client(tmp_path)

    home = client.get("/", headers={"Accept-Encoding": "gzip", "X-Forwarded-Proto": "https"})
    assert home.status_code == 200
    assert home.headers.get("content-encoding") == "gzip"
    assert "accept-encoding" in home.headers.get("vary", "").lower()
    assert "max-age=31536000" in home.headers.get("strict-transport-security", "")

    webp = client.get("/static/icon-192.webp")
    assert webp.status_code == 200
    assert webp.headers.get("content-type", "").startswith("image/webp")
    assert len(webp.content) > 500


def test_dashboard_cache_hit_and_invalidation(tmp_path: Path):
    _reset_runtime_state()
    client, _ = _make_test_client(tmp_path)

    first = client.get("/api/dashboard")
    assert first.status_code == 200
    assert first.headers.get("x-cache") == "MISS"

    second = client.get("/api/dashboard")
    assert second.status_code == 200
    assert second.headers.get("x-cache") == "HIT"
    assert second.json() == first.json()

    # Upload a document and confirm dashboard cache is invalidated
    up = client.post(
        "/api/documents/upload",
        files=[("files", ("ml_notes.txt", b"Gradient descent optimizes loss functions efficiently.", "text/plain"))],
    )
    assert up.status_code == 200

    third = client.get("/api/dashboard")
    assert third.status_code == 200
    assert third.headers.get("x-cache") == "MISS"


def test_documents_and_performance_pagination(tmp_path: Path):
    _reset_runtime_state()
    client, _ = _make_test_client(tmp_path)

    for idx in range(2):
        up = client.post(
            "/api/documents/upload",
            files=[("files", (f"note_{idx}.txt", f"Topic {idx} study notes content.".encode(), "text/plain"))],
        )
        assert up.status_code == 200

    page1 = client.get("/api/documents?limit=1&offset=0")
    assert page1.status_code == 200
    d1 = page1.json()
    assert len(d1["documents"]) == 1
    assert d1["total"] == 2
    assert d1["limit"] == 1
    assert d1["offset"] == 0
    assert d1["has_more"] is True

    page2 = client.get("/api/documents?limit=1&offset=1")
    d2 = page2.json()
    assert len(d2["documents"]) == 1
    assert d2["has_more"] is False
    assert d1["documents"][0]["id"] != d2["documents"][0]["id"]

    # Generate & submit 2 quizzes via HTTP API to test workspace-scoped pagination + executemany save
    doc_id = d1["documents"][0]["id"]
    for _ in range(2):
        gen = client.post(
            "/api/quiz/generate",
            json={"document_id": doc_id, "num_questions": 1, "quiz_difficulty": "Easy"},
        )
        assert gen.status_code == 200
        gdata = gen.json()
        r = client.post(
            "/api/quiz/submit",
            json={
                "quiz_id": gdata["quiz_id"],
                "questions": gdata["questions"],
                "user_answers": {"0": "A"},
            },
        )
        assert r.status_code == 200

    perf1 = client.get("/api/performance?limit=1&offset=0")
    assert perf1.status_code == 200
    p1 = perf1.json()
    assert len(p1["attempts"]) == 1
    assert p1["pagination"]["total"] == 2
    assert p1["pagination"]["limit"] == 1
    assert p1["pagination"]["offset"] == 0
    assert p1["pagination"]["has_more"] is True


def test_quiz_submit_idempotency_key_replays_without_duplicate(tmp_path: Path):
    _reset_runtime_state()
    client, _ = _make_test_client(tmp_path)

    up = client.post(
        "/api/documents/upload",
        files=[("files", ("idem_note.txt", b"Arithmetic and regularization study notes.", "text/plain"))],
    )
    assert up.status_code == 200
    doc_id = up.json()["documents"][0]["id"]
    gen = client.post(
        "/api/quiz/generate",
        json={"document_id": doc_id, "num_questions": 1, "quiz_difficulty": "Easy"},
    )
    assert gen.status_code == 200
    gdata = gen.json()
    payload = {
        "quiz_id": gdata["quiz_id"],
        "questions": gdata["questions"],
        "user_answers": {"0": "A"},
    }
    headers = {"Idempotency-Key": "idem-unique-123"}

    first = client.post("/api/quiz/submit", json=payload, headers=headers)
    assert first.status_code == 200
    assert first.headers.get("x-idempotent-replay") is None

    second = client.post("/api/quiz/submit", json=payload, headers=headers)
    assert second.status_code == 200
    assert second.headers.get("x-idempotent-replay") == "true"
    assert second.json()["result_id"] == first.json()["result_id"]

    # Confirm only 1 row was saved in SQLite
    perf = client.get("/api/performance?limit=10&offset=0")
    assert perf.json()["pagination"]["total"] == 1


def test_rbac_admin_endpoints_and_role_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _reset_runtime_state()
    client, _ = _make_test_client(tmp_path)

    # Unauthenticated -> 401
    assert client.get("/api/admin/metrics").status_code == 401
    assert client.post("/api/admin/backup").status_code == 401

    student_user = VerifiedFirebaseUser(
        uid="stu-1",
        email="student@example.com",
        phone_number="",
        name="Student",
        picture="",
        sign_in_provider="google.com",
        role="student",
    )
    admin_user = VerifiedFirebaseUser(
        uid="adm-1",
        email="admin@example.com",
        phone_number="",
        name="Admin",
        picture="",
        sign_in_provider="google.com",
        role="admin",
    )

    assert not has_role(student_user, "admin")
    assert has_role(admin_user, "admin")
    assert has_role(admin_user, "student")
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com, owner@example.com")
    assert resolve_role_for_email("ADMIN@example.com") == "admin"
    assert resolve_role_for_email("student@example.com") == "student"

    with patch("app.verify_firebase_id_token", return_value=student_user):
        hdr = {"Authorization": "Bearer fake-student-token"}
        assert client.get("/api/admin/metrics", headers=hdr).status_code == 403
        assert client.post("/api/admin/backup", headers=hdr).status_code == 403

    with patch("app.verify_firebase_id_token", return_value=admin_user):
        hdr = {"Authorization": "Bearer fake-admin-token"}
        metrics = client.get("/api/admin/metrics", headers=hdr)
        assert metrics.status_code == 200
        body = metrics.json()
        assert "circuit_breakers" in body
        assert "jobs" in body

        backup = client.post("/api/admin/backup", headers=hdr)
        assert backup.status_code == 200
        assert backup.json()["ok"] is True
        assert backup.json()["size_bytes"] > 0
        # Clean up created backup artifact inside repo data/backups
        created_path = Path("data/backups") / backup.json()["backup_file"]
        if created_path.exists():
            created_path.unlink()


def test_rate_limiter_circuit_breaker_and_log_redaction():
    limiter = SlidingWindowRateLimiter()
    allowed1, _, rem1 = limiter.check("ip:abc", limit=2, window_seconds=60)
    allowed2, _, rem2 = limiter.check("ip:abc", limit=2, window_seconds=60)
    allowed3, retry3, rem3 = limiter.check("ip:abc", limit=2, window_seconds=60)
    assert allowed1 is True and rem1 == 1
    assert allowed2 is True and rem2 == 0
    assert allowed3 is False and retry3 >= 1 and rem3 == 0

    cb = CircuitBreaker(name="test", failure_threshold=2, recovery_seconds=1.0)
    assert cb.state == "closed"
    cb.record_failure()
    assert cb.state == "closed"
    cb.record_failure()
    assert cb.state == "open"
    assert cb.allow_request() is False
    time.sleep(1.05)
    assert cb.state == "half_open"
    assert cb.allow_request() is True
    cb.record_success()
    assert cb.state == "closed"

    fake_key = "AIza" + "X" * 35
    fake_groq = "gsk_" + "Y" * 30
    assert "[REDACTED]" in redact_secrets(f"key={fake_key}")
    assert fake_key not in redact_secrets(f"key={fake_key}")
    assert fake_groq not in redact_secrets(f"key={fake_groq}")

    fmt = JsonLogFormatter()
    rec = logging.LogRecord(
        name="sda",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=f"calling provider with {fake_key}",
        args=(),
        exc_info=None,
    )
    rec.structured_fields = {"authorization": "Bearer secret", "x-gemini-api-key": fake_key, "status": 200}
    parsed = json.loads(fmt.format(rec))
    assert "authorization" not in parsed
    assert "x-gemini-api-key" not in parsed
    assert fake_key not in parsed["message"]
    assert parsed["status"] == 200


def test_backup_sqlite_script_creates_valid_gzip_and_prunes(tmp_path: Path):
    db_path = tmp_path / "source.db"
    db = DatabaseManager(db_path)
    doc = db.insert_document(
        doc_id="doc_backup_1",
        filename="backup_test.pdf",
        file_hash="hash_backup_1",
        file_size=123,
        file_type="pdf",
        page_count=1,
        chunk_count=1,
    )
    assert doc["id"] == "doc_backup_1"

    out_dir = tmp_path / "backups"
    archive1 = backup_sqlite_db(db_path, out_dir, keep=1)
    assert archive1.exists()
    assert archive1.suffix == ".gz"

    restored = tmp_path / "restored.db"
    with gzip.open(archive1, "rb") as src, restored.open("wb") as dst:
        dst.write(src.read())

    with sqlite3.connect(str(restored)) as conn:
        row = conn.execute("SELECT filename FROM documents WHERE id = ?", ("doc_backup_1",)).fetchone()
        assert row and row[0] == "backup_test.pdf"

    # Second backup with keep=1 should prune older backup
    time.sleep(1.05)
    archive2 = backup_sqlite_db(db_path, out_dir, keep=1)
    archives = list(out_dir.glob("*.sqlite.gz"))
    assert len(archives) == 1
    assert archives[0] == archive2
