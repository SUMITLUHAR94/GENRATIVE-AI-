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

    # Main site links to /discover on desktop, hero, and mobile bottom nav
    home = client.get("/")
    assert home.status_code == 200
    assert 'href="/discover"' in home.text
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
