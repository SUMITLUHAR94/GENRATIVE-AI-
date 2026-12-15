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
from utils.helpers import chunk_text, clean_text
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
