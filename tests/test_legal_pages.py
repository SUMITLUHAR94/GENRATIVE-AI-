"""Tests for /privacy, /terms, /refund, and /contact legal/support pages."""

from __future__ import annotations

from pathlib import Path

from tests.test_web_app import _make_test_client


def test_legal_and_contact_pages_served_and_linked(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)

    expectations = {
        "/privacy": "Privacy Policy",
        "/privacy-policy": "Privacy Policy",
        "/terms": "Terms of Service",
        "/terms-of-service": "Terms of Service",
        "/refund": "Refund &amp; Cancellation Policy",
        "/refund-policy": "Refund &amp; Cancellation Policy",
        "/contact": "About &amp; Contact Us",
        "/about": "About &amp; Contact Us",
    }
    for path, heading in expectations.items():
        res = client.get(path)
        assert res.status_code == 200, f"{path} failed with {res.status_code}"
        assert heading in res.text
        assert "SDA: Study &amp; Discovery AI" in res.text or "SDA: Study & Discovery AI" in res.text
        assert 'href="/"' in res.text

    sm = client.get("/sitemap.xml")
    assert sm.status_code == 200
    for canonical in ("/privacy", "/terms", "/refund", "/contact"):
        assert canonical in sm.text

    home = client.get("/")
    assert home.status_code == 200
    assert 'id="settingsLegalCard"' in home.text
    for canonical in ("/privacy", "/terms", "/refund", "/contact"):
        assert f'href="{canonical}"' in home.text
