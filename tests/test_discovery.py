"""Tests for the Google-like /discover page, AI Chat, and DiscoveryService."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from services.discovery_service import DiscoveryService, _safe_http_url, _strip_html
from tests.test_web_app import _make_test_client


def test_discover_page_and_sitemap_and_links(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)

    page = client.get("/discover")
    assert page.status_code == 200
    assert "no-store" in page.headers.get("cache-control", "")
    assert "SDA" in page.text
    assert "Discover" in page.text
    assert 'id="searchForm"' in page.text
    assert 'id="chatComposerForm"' in page.text
    assert 'id="modeTabs"' in page.text

    # Main site integrates Discover natively (no reload / no replay splash)
    home = client.get("/")
    assert home.status_code == 200
    assert 'data-view="Discover"' in home.text
    assert 'id="discSearchForm"' in home.text
    assert 'id="topbarDiscoverBtn"' in home.text
    assert 'id="mobileBottomDiscoverBtn"' in home.text

    sm = client.get("/sitemap.xml")
    assert sm.status_code == 200
    assert "/discover" in sm.text


def test_api_discover_validation_and_response(tmp_path: Path):
    client, gemini_svc = _make_test_client(tmp_path)

    empty = client.post("/api/discover", json={"query": "   "})
    assert empty.status_code == 400

    gemini_svc.generate_text.return_value = "Attention mechanisms weight tokens dynamically [Web 1]."

    fake_wiki = [
        {
            "title": "Attention (machine learning)",
            "url": "https://en.wikipedia.org/wiki/Attention_(machine_learning)",
            "domain": "en.wikipedia.org",
            "snippet": "In machine learning, attention is a technique...",
            "source": "Wikipedia",
        }
    ]
    fake_scholar = [
        {
            "title": "Attention Is All You Need",
            "url": "https://arxiv.org/abs/1706.03762",
            "domain": "arxiv.org",
            "authors": ["Ashish Vaswani"],
            "venue": "NeurIPS",
            "year": 2017,
            "cited_by_count": 100000,
            "is_open_access": True,
        }
    ]

    with (
        patch.object(DiscoveryService, "search_wikipedia", return_value=fake_wiki),
        patch.object(DiscoveryService, "search_duckduckgo", return_value=[]),
        patch.object(DiscoveryService, "search_scholar", return_value=fake_scholar),
    ):
        resp = client.post(
            "/api/discover",
            json={
                "query": "transformer attention mechanism",
                "mode": "all",
                "history": [{"role": "user", "content": "Hi"}],
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["ai_overview"].startswith("Attention mechanisms")
        assert len(data["web_results"]) == 1
        assert len(data["scholar_results"]) == 1
        assert data["total_sources"] == 2
        assert len(data["follow_ups"]) >= 2


def test_api_discover_suggest_and_cache(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)

    short = client.get("/api/discover/suggest?q=a")
    assert short.status_code == 200
    assert short.json()["suggestions"] == []

    with patch.object(DiscoveryService, "suggest", return_value=["Quantum computing", "Quantum entanglement"]):
        first = client.get("/api/discover/suggest?q=quant_unique_test")
        assert first.status_code == 200
        assert first.headers.get("x-cache") == "MISS"
        assert "Quantum computing" in first.json()["suggestions"]

        second = client.get("/api/discover/suggest?q=quant_unique_test")
        assert second.status_code == 200
        assert second.headers.get("x-cache") == "HIT"


def test_discovery_helpers_sanitize_html_and_urls():
    assert _strip_html("<b>Hello</b> &amp; <i>world</i>") == "Hello & world"
    assert _safe_http_url("https://example.com/a") == "https://example.com/a"
    assert _safe_http_url("javascript:alert(1)") == ""
    assert _safe_http_url("data:text/html,hi") == ""


def test_user_workspace_isolation_for_discover_threads_and_tutor_history(tmp_path: Path):
    from services.auth_service import VerifiedFirebaseUser

    client, _ = _make_test_client(tmp_path)

    user_a = VerifiedFirebaseUser(uid="uid-alice-123", email="alice@example.com", name="Alice")
    user_b = VerifiedFirebaseUser(uid="uid-bob-456", email="bob@example.com", name="Bob")

    def fake_verify(token: str):
        if token == "token-alice":
            return user_a
        if token == "token-bob":
            return user_b
        return None

    with patch("app.verify_firebase_id_token", side_effect=fake_verify):
        headers_a = {"Authorization": "Bearer token-alice"}
        headers_b = {"Authorization": "Bearer token-bob"}

        # Alice creates a Discover thread
        save_a = client.post(
            "/api/discover/threads",
            headers=headers_a,
            json={
                "title": "Alice secret quantum notes",
                "mode": "all",
                "source_count": 4,
                "messages": [{"role": "user", "content": "Explain qubits"}, {"role": "assistant", "content": "Qubits superpose."}],
            },
        )
        assert save_a.status_code == 201
        tid_a = save_a.json()["thread"]["id"]

        # Bob saves a thread attempting to reuse Alice's thread ID (must NOT overwrite Alice)
        save_b = client.post(
            "/api/discover/threads",
            headers=headers_b,
            json={
                "id": tid_a,
                "title": "Bob organic chemistry",
                "mode": "scholar",
                "source_count": 2,
                "messages": [{"role": "user", "content": "Benzene ring"}],
            },
        )
        assert save_b.status_code == 201
        tid_b = save_b.json()["thread"]["id"]
        assert tid_b != tid_a

        # Each user only sees their own thread space
        list_a = client.get("/api/discover/threads", headers=headers_a)
        list_b = client.get("/api/discover/threads", headers=headers_b)
        assert list_a.status_code == 200 and list_b.status_code == 200
        assert [t["title"] for t in list_a.json()["threads"]] == ["Alice secret quantum notes"]
        assert [t["title"] for t in list_b.json()["threads"]] == ["Bob organic chemistry"]
        assert list_a.json()["workspace_id"] != list_b.json()["workspace_id"]

        # Bob cannot delete Alice's thread
        del_cross = client.delete(f"/api/discover/threads/{tid_a}", headers=headers_b)
        assert del_cross.status_code == 404

        # Clearing Alice's threads leaves Bob's intact
        clear_a = client.delete("/api/discover/threads", headers=headers_a)
        assert clear_a.status_code == 200
        assert clear_a.json()["cleared"] == 1
        assert client.get("/api/discover/threads", headers=headers_a).json()["threads"] == []
        assert [t["title"] for t in client.get("/api/discover/threads", headers=headers_b).json()["threads"]] == ["Bob organic chemistry"]

        # Tutor chat history is also isolated per UID
        ws_a = list_a.json()["workspace_id"]
        ws_b = list_b.json()["workspace_id"]
        assert ws_a != ws_b
        db = client.app.state.services.db
        from database.db import request_workspace
        with request_workspace(ws_a):
            db.save_chat_message(
                session_id="default_session",
                user_message="Alice private question",
                ai_response="Alice private answer",
            )
        with request_workspace(ws_b):
            db.save_chat_message(
                session_id="default_session",
                user_message="Bob private question",
                ai_response="Bob private answer",
            )

        hist_a = client.get("/api/tutor/history?session_id=default_session", headers=headers_a).json()["history"]
        hist_b = client.get("/api/tutor/history?session_id=default_session", headers=headers_b).json()["history"]
        assert [m["user_message"] for m in hist_a] == ["Alice private question"]
        assert [m["user_message"] for m in hist_b] == ["Bob private question"]

