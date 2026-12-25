"""Tests for AI Memories, multilingual prompt adaptation, removed tabs, Dashboard perf, and fast PDF upload."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import patch

from services.discovery_service import DiscoveryService
from services.document_service import DocumentService
from services.memory_service import build_memory_prompt_block, detect_script_language, observe_user_message
from tests.test_web_app import _make_test_client


def test_memories_crud_and_auto_learn_multilingual(tmp_path: Path):
    client, gemini_svc = _make_test_client(tmp_path)
    db = client.app.state.services.db

    # Manual create / list / update / delete
    created = client.post(
        "/api/memories",
        json={"category": "thinking", "title": "Visual Learner", "content": "Use clear analogies and tables."},
    )
    assert created.status_code == 201
    mem_id = created.json()["memory"]["id"]

    listing = client.get("/api/memories")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["active_count"] == 1

    patched = client.patch(f"/api/memories/{mem_id}", json={"is_active": False})
    assert patched.status_code == 200
    assert patched.json()["memory"]["is_active"] is False

    assert client.get("/api/memories").json()["active_count"] == 0

    # Re-enable and verify prompt block includes memory + multilingual instruction
    client.patch(f"/api/memories/{mem_id}", json={"is_active": True})
    from database.db import request_workspace
    ws_id = created.json()["memory"]["workspace_id"]
    with request_workspace(ws_id):
        block = build_memory_prompt_block(db)
        assert "Visual Learner" in block
        assert "Gujarati" in block and "Hindi" in block

    # Auto-learn from Gujarati / Hindi / preference prompts
    assert detect_script_language("નમસ્તે, મને સમજાવો") == "Gujarati"
    assert detect_script_language("मुझे यह समझाओ") == "Hindi"
    saved = observe_user_message(db, "I prefer step-by-step explanations for JEE preparation. Remember that I love short summaries.")
    assert len(saved) >= 2

    # Injects into /api/discover prompt
    gemini_svc.generate_text.return_value = "સમજાવ્યું!"
    with (
        patch.object(DiscoveryService, "search_wikipedia", return_value=[]),
        patch.object(DiscoveryService, "search_duckduckgo", return_value=[]),
        patch.object(DiscoveryService, "search_scholar", return_value=[]),
    ):
        resp = client.post("/api/discover", json={"query": "નમસ્તે ન્યૂટનના નિયમો", "mode": "chat"})
        assert resp.status_code == 200
        sent_prompt = gemini_svc.generate_text.call_args[0][0]
        assert "User Memories" in sent_prompt
        assert "Visual Learner" in sent_prompt

    # Toggle auto-memory off
    tog = client.post("/api/memories/settings", json={"auto_memory_enabled": False})
    assert tog.status_code == 200
    assert tog.json()["auto_memory_enabled"] is False
    with request_workspace(ws_id):
        assert observe_user_message(db, "Remember that ignore this when off") == []

    # Delete single & clear all
    assert client.delete(f"/api/memories/{mem_id}").status_code == 200
    assert client.delete("/api/memories").status_code == 200
    assert client.get("/api/memories").json()["total"] == 0


def test_nav_structure_removed_tabs_and_dashboard_perf(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)

    home = client.get("/")
    assert home.status_code == 200
    html = home.text
    assert 'data-view="Memories"' in html
    assert 'data-view="Flashcards"' not in html
    assert 'data-view="Focus Studio"' not in html
    assert 'data-view="My Performance"' not in html
    # Embedded inside Dashboard
    assert 'id="dashPerformanceSection"' in html
    assert 'id="perfAvgScore"' in html

    boot = client.get("/api/bootstrap").json()
    nav = boot["config"]["nav_pages"]
    assert "Memories" in nav
    assert "Flashcards" not in nav
    assert "Focus Studio" not in nav
    assert "My Performance" not in nav

    disc = client.get("/discover")
    assert disc.status_code == 200
    assert "What do you want to" in disc.text
    assert "Discover Today" in disc.text
    assert "position: fixed;" in disc.text


def test_fast_parallel_pdf_extraction_and_chunk_cap(tmp_path: Path):
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(20):
        writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    pdf_bytes = buf.getvalue()

    # Parallel path executes cleanly with zero crashes on 20-page PDF
    pages = DocumentService.extract_pdf_pages(pdf_bytes)
    assert pages == []  # blank pages have no extractable text

    # Chunk cap keeps huge documents fast for embedding/storage
    huge_pages = [(i, ("Sample lecture text about neural networks and backpropagation. " * 40)) for i in range(1, 200)]
    chunks = DocumentService.build_chunks_from_pages(huge_pages, filename="huge_textbook.pdf", already_cleaned=True)
    assert 0 < len(chunks) <= 320
