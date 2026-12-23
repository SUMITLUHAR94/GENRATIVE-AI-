"""Automated tests for ChromaDB storage, RAG retrieval, and chat persistence."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from database.db import DatabaseManager
from services.chroma_service import ChromaService
from services.rag_service import RAGService


def test_chroma_store_and_rag_pipeline(tmp_path: Path):
    db = DatabaseManager(tmp_path / "rag.db")
    chroma = ChromaService(persist_directory=tmp_path / "chroma_db", collection_name="test_notes")

    chunks = [
        {
            "text": "A deadlock occurs when processes wait indefinitely for resources held by each other.",
            "filename": "os_unit2.pdf",
            "page_number": 4,
            "chunk_index": 0,
        },
        {
            "text": "The four Coffman conditions for deadlock are mutual exclusion, hold and wait, no preemption, and circular wait.",
            "filename": "os_unit2.pdf",
            "page_number": 5,
            "chunk_index": 1,
        },
    ]
    embeddings = [
        [1.0, 0.0, 0.0],
        [0.8, 0.6, 0.0],
    ]
    added = chroma.add_document_chunks("doc-os", chunks, embeddings)
    assert added == 2
    assert chroma.count_chunks() == 2
    assert len(chroma.get_document_chunks("doc-os")) == 2
    # Cached hit returns identical ordering cleanly
    assert len(chroma.get_document_chunks("doc-os")) == 2

    mock_embed = MagicMock()
    mock_embed.embed_query.return_value = [0.95, 0.2, 0.0]

    mock_gemini = MagicMock()
    mock_gemini.generate_text.return_value = "**From Your Notes**\nA deadlock happens when processes wait forever [os_unit2.pdf, p. 4]."

    rag = RAGService(
        db=db,
        embedding_service=mock_embed,
        chroma_service=chroma,
        gemini_service=mock_gemini,
    )

    response = rag.ask_tutor(
        question="What are Coffman conditions for deadlock?",
        session_id="sess-1",
        difficulty="Intermediate",
    )

    assert "From Your Notes" in response["answer"]
    assert len(response["sources"]) >= 1
    assert response["sources"][0]["filename"] == "os_unit2.pdf"

    # Verify chat history persisted in SQLite
    history = db.get_chat_history(session_id="sess-1")
    assert len(history) == 1
    assert history[0]["user_message"] == "What are Coffman conditions for deadlock?"
    assert len(history[0]["sources"]) >= 1

    # Verify deleting document chunks cleans ChromaDB
    chroma.delete_document_chunks("doc-os")
    assert chroma.count_chunks() == 0

    # Verify backend automatic retrieval chunk count inference
    assert RAGService.infer_auto_top_k("Define deadlock", available_chunks=10) == 4
    assert RAGService.infer_auto_top_k("Summarize all key exam topics and compare them", available_chunks=10) == 7
    assert RAGService.infer_auto_top_k("Summarize all topics", available_chunks=3) == 3
