"""Automated tests for document validation, extraction, chunking, and deduplication."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from docx import Document as DocxDocument

from database.db import DatabaseManager
from services.document_service import (
    DocumentProcessingError,
    DocumentService,
    DuplicateDocumentError,
)
from utils.helpers import chunk_text, clean_text, compute_auto_chunk_params
from utils.validators import ValidationError, validate_uploaded_file


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    doc = DocxDocument()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_validate_uploaded_file_rules():
    ext, ftype = validate_uploaded_file("lecture_notes.pdf", 1024)
    assert ext == ".pdf"
    assert ftype == "PDF"

    # Files up to 250 MB (including >25 MB) are accepted
    ext_large, ftype_large = validate_uploaded_file("textbook.pdf", 100 * 1024 * 1024)
    assert (ext_large, ftype_large) == (".pdf", "PDF")

    with pytest.raises(ValidationError, match="250 MB"):
        validate_uploaded_file("oversized.pdf", 251 * 1024 * 1024)

    with pytest.raises(ValidationError):
        validate_uploaded_file("malware.exe", 512)

    with pytest.raises(ValidationError):
        validate_uploaded_file("empty.txt", 0)


def test_clean_and_chunk_text():
    raw = "Chapter 1\r\n\r\n\r\nOperating   Systems\x00 manage hardware. " * 40
    cleaned = clean_text(raw)
    assert "\x00" not in cleaned
    chunks = chunk_text(cleaned, chunk_size=200, chunk_overlap=40)
    assert len(chunks) > 1
    assert all(len(c) <= 200 for c in chunks)


def test_process_upload_txt_docx_duplicate_and_delete(tmp_path: Path):
    db = DatabaseManager(tmp_path / "test.db")
    mock_embed = MagicMock()
    mock_embed.embed_texts.side_effect = lambda texts: [[0.1, 0.2, 0.3] for _ in texts]
    mock_chroma = MagicMock()

    svc = DocumentService(
        db=db,
        embedding_service=mock_embed,
        chroma_service=mock_chroma,
        upload_dir=tmp_path / "uploads",
    )

    txt_bytes = b"Virtual memory allows execution of processes not completely in RAM."
    record = svc.process_upload("os_notes.txt", txt_bytes)
    assert record["filename"] == "os_notes.txt"
    assert record["file_type"] == "TXT"
    assert record["chunk_count"] >= 1
    assert mock_chroma.add_document_chunks.called

    # Duplicate upload should be rejected
    with pytest.raises(DuplicateDocumentError):
        svc.process_upload("os_notes_copy.txt", txt_bytes)

    # DOCX extraction
    docx_bytes = _make_docx_bytes(["Paging divides memory into fixed-size frames."])
    docx_rec = svc.process_upload("paging.docx", docx_bytes)
    assert docx_rec["file_type"] == "DOCX"

    # Empty whitespace TXT should fail gracefully
    with pytest.raises(DocumentProcessingError):
        svc.process_upload("blank.txt", b"    \n\t  ")

    # Delete document
    assert svc.delete_document(record["id"]) is True
    assert db.get_document_by_id(record["id"]) is None
    mock_chroma.delete_document_chunks.assert_called_with(record["id"])


def test_backend_auto_chunking_adapts_to_document_size():
    short_pages = [(1, "Short summary note. " * 20)]
    short_size, short_overlap = compute_auto_chunk_params(short_pages, "short.txt")
    assert (short_size, short_overlap) == (550, 90)

    slide_pages = [(i, "Bullet slide content. " * 10) for i in range(1, 16)]
    slide_size, slide_overlap = compute_auto_chunk_params(slide_pages, "slides.pdf")
    assert (slide_size, slide_overlap) == (650, 110)

    medium_pages = [(1, "Medium lecture notes explaining memory management. " * 120)]
    med_size, med_overlap = compute_auto_chunk_params(medium_pages, "chapter.docx")
    assert (med_size, med_overlap) == (900, 150)

    large_pages = [(i, "Long textbook chapter body. " * 100) for i in range(1, 25)]
    large_size, large_overlap = compute_auto_chunk_params(large_pages, "textbook.pdf")
    assert (large_size, large_overlap) == (1200, 200)

    mega_pages = [(i, "Detailed graduate lecture treatise. " * 150) for i in range(1, 30)]
    mega_size, mega_overlap = compute_auto_chunk_params(mega_pages, "book.pdf")
    assert (mega_size, mega_overlap) == (1600, 220)

    built = DocumentService.build_chunks_from_pages(short_pages, "short.txt")
    assert len(built) >= 1
    assert all(len(item["text"]) <= 550 for item in built)


def test_document_content_cache_and_invalidation(tmp_path: Path):
    db = DatabaseManager(tmp_path / "cache.db")
    mock_embed = MagicMock()
    mock_embed.embed_texts.side_effect = lambda texts: [[0.1, 0.2, 0.3] for _ in texts]
    mock_chroma = MagicMock()
    mock_chroma.get_document_chunks.return_value = [
        {"text": "Page 1 content.", "metadata": {"page_number": 1, "chunk_index": 0}}
    ]
    svc = DocumentService(
        db=db,
        embedding_service=mock_embed,
        chroma_service=mock_chroma,
        upload_dir=tmp_path / "uploads",
    )
    record = svc.process_upload("cache_note.txt", b"Page 1 content.")
    first = svc.get_document_content(record["id"])
    second = svc.get_document_content(record["id"])
    assert first == second
    assert mock_chroma.get_document_chunks.call_count == 1
    assert svc.delete_document(record["id"]) is True
    svc.get_document_content(record["id"])
    assert mock_chroma.get_document_chunks.call_count == 2
