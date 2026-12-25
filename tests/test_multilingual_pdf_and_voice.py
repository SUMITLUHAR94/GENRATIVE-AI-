"""Tests for scanned/multilingual PDF Gemini OCR fallback and fast world-language TTS."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

from services.document_service import DocumentService
from services.voice_service import VoiceService, detect_tts_language_code
from tests.test_web_app import _make_test_client


def _blank_pdf_bytes() -> bytes:
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_scanned_gujarati_pdf_uses_gemini_ocr_fallback(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)
    pdf_bytes = _blank_pdf_bytes()

    # Without Gemini key -> actionable message (not legacy "convert with OCR before uploading")
    with patch("app.get_gemini_api_key", return_value=""):
        no_key_resp = client.post(
            "/api/documents/upload",
            files=[("files", ("Std-10_GujaratiMedium.pdf", pdf_bytes, "application/pdf"))],
        )
    assert no_key_resp.status_code in (200, 400)
    err_text = " ".join(no_key_resp.json().get("errors", []))
    assert "Connect a free Gemini API key" in err_text

    # With Gemini key header -> automatically invokes Gemini Multimodal OCR & indexes Gujarati text
    fake_ocr_pages = [(1, "ભારતનો ઇતિહાસ અને સામાજિક વિજ્ઞાન પ્રકરણ ૧.")]
    with patch("services.document_service.extract_pdf_pages_with_gemini_ocr", return_value=fake_ocr_pages) as mock_ocr:
        ok_resp = client.post(
            "/api/documents/upload",
            headers={"X-Gemini-API-Key": "AIzaFakeTestKeyForOcrUnitTest123456"},
            files=[("files", ("Std-10_GujaratiMedium.pdf", pdf_bytes, "application/pdf"))],
        )
        assert ok_resp.status_code == 200
        mock_ocr.assert_called_once()
        uploaded = ok_resp.json()["uploaded"]
        assert len(uploaded) == 1
        assert uploaded[0]["ocr_used"] is True
        assert "Gujarati" in uploaded[0]["detected_language"]
        assert uploaded[0]["page_count"] == 1


def test_world_language_tts_detection_and_caching():
    assert detect_tts_language_code("નમસ્તે કેમ છો") == "gu-IN"
    assert detect_tts_language_code("नमस्ते दुनिया") == "hi-IN"
    assert detect_tts_language_code("வணக்கம் உலகம்") == "ta-IN"
    assert detect_tts_language_code("مرحبا بالعالم") == "ar-SA"
    assert detect_tts_language_code("Привет мир") == "ru-RU"
    assert detect_tts_language_code("こんにちは世界") == "ja-JP"
    assert detect_tts_language_code("안녕하세요 세계") == "ko-KR"
    assert detect_tts_language_code("你好世界") == "zh-CN"
    assert detect_tts_language_code("สวัสดีครับ") == "th-TH"
    assert detect_tts_language_code("שלום עולם") == "he-IL"
    assert detect_tts_language_code("Γεια σας") == "el-GR"
    assert detect_tts_language_code("Hola mundo", explicit_lang="es-ES") == "es-ES"

    svc = VoiceService(api_key="")
    fake_wav = b"RIFF\x24\x00\x00\x00WAVEfmt test-cached-wav"
    with patch.object(svc, "_synthesize_with_gemini", return_value=fake_wav) as mock_gem:
        r1 = svc.synthesize_wav("નમસ્તે મિત્રો આ પરીક્ષણ છે", language="gu-IN", gemini_api_key="AIzaFakeTtsCacheKey1234567890")
        r2 = svc.synthesize_wav("નમસ્તે મિત્રો આ પરીક્ષણ છે", language="gu-IN", gemini_api_key="AIzaFakeTtsCacheKey1234567890")
        assert r1 == r2
        assert r1[1] == "gu-IN"
        assert r1[2] == "gemini"
        # Second call MUST hit LRU audio cache instead of calling Gemini again!
        assert mock_gem.call_count == 1
