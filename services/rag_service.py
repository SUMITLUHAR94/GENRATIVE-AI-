"""Retrieval-Augmented Generation (RAG) AI Tutor service."""

from __future__ import annotations

from typing import Any

from config import TOP_K_RETRIEVAL
from database.db import DatabaseManager
from services.chroma_service import ChromaService
from services.embedding_service import EmbeddingService
from services.gemini_service import GeminiService
from utils.prompts import build_rag_tutor_prompt


class RAGServiceError(Exception):
    """Raised when the RAG pipeline fails."""


class RAGService:
    """Conversational AI Tutor grounded in ChromaDB vector retrieval."""

    def __init__(
        self,
        db: DatabaseManager,
        embedding_service: EmbeddingService,
        chroma_service: ChromaService,
        gemini_service: GeminiService,
    ) -> None:
        self.db = db
        self.embedding_service = embedding_service
        self.chroma_service = chroma_service
        self.gemini_service = gemini_service

    def retrieve_context(
        self,
        question: str,
        document_id: str | None = None,
        top_k: int = TOP_K_RETRIEVAL,
    ) -> list[dict[str, Any]]:
        """Embed the student's question and retrieve top-k matching chunks."""
        query_vec = self.embedding_service.embed_query(question)
        return self.chroma_service.query_similar(
            query_embedding=query_vec,
            n_results=top_k,
            document_id=document_id,
        )

    @staticmethod
    def _extract_unique_sources(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Deduplicate retrieved source citations by filename and page number."""
        seen: set[tuple[str, int]] = set()
        sources: list[dict[str, Any]] = []
        for chunk in chunks:
            meta = chunk.get("metadata", {})
            filename = str(meta.get("filename", "Unknown"))
            page = int(meta.get("page_number", 1))
            key = (filename, page)
            if key not in seen:
                seen.add(key)
                sources.append(
                    {
                        "filename": filename,
                        "page_number": page,
                        "similarity": round(float(chunk.get("similarity", 0.0)), 3),
                    }
                )
        return sources

    def ask_tutor(
        self,
        question: str,
        session_id: str,
        difficulty: str = "Intermediate",
        document_id: str | None = None,
        include_examples: bool = True,
        allow_general_context: bool = True,
        top_k: int = TOP_K_RETRIEVAL,
    ) -> dict[str, Any]:
        """Run end-to-end RAG: retrieve chunks, query Gemini, and persist chat history."""
        cleaned_question = (question or "").strip()
        if not cleaned_question:
            raise RAGServiceError("Please enter a question.")

        if self.chroma_service.count_chunks() == 0:
            raise RAGServiceError(
                "No study notes have been indexed yet. Please upload notes first on the Upload Notes page."
            )

        retrieved = self.retrieve_context(
            question=cleaned_question,
            document_id=document_id,
            top_k=top_k,
        )
        # Filter out extremely low-relevance matches while keeping top fallback if all are low
        relevant = [c for c in retrieved if c.get("similarity", 0.0) >= 0.2]
        if not relevant and retrieved:
            relevant = retrieved[:2]

        history = self.db.get_chat_history(session_id=session_id, limit=12)
        prompt = build_rag_tutor_prompt(
            question=cleaned_question,
            retrieved_chunks=relevant,
            chat_history=history,
            difficulty=difficulty,
            include_examples=include_examples,
            allow_general_context=allow_general_context,
        )

        answer = self.gemini_service.generate_text(prompt, temperature=0.3)
        sources = self._extract_unique_sources(relevant)

        self.db.save_chat_message(
            session_id=session_id,
            user_message=cleaned_question,
            ai_response=answer,
            document_id=document_id,
            sources=sources,
        )

        return {
            "answer": answer,
            "sources": sources,
            "retrieved_chunks": relevant,
        }
