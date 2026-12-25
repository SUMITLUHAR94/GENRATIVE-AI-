"""Retrieval-Augmented Generation (RAG) AI Tutor service."""

from __future__ import annotations

from typing import Any

from config import TOP_K_RETRIEVAL
from database.db import DatabaseManager
from services.chroma_service import ChromaService
from services.embedding_service import EmbeddingService
from services.gemini_service import GeminiService
from utils.prompts import build_rag_tutor_prompt, infer_difficulty_from_prompt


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
        total_chunks: int | None = None,
    ) -> list[dict[str, Any]]:
        """Embed the student's question and retrieve top-k matching chunks."""
        query_vec = self.embedding_service.embed_query(question)
        return self.chroma_service.query_similar(
            query_embedding=query_vec,
            n_results=top_k,
            document_id=document_id,
            total_chunks=total_chunks,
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

    @staticmethod
    def infer_auto_top_k(question: str, available_chunks: int = 0) -> int:
        """Automatically select optimal retrieval chunk count from question intent."""
        q = (question or "").strip().lower()
        broad_cues = (
            "summarize",
            "summary",
            "overview",
            "compare",
            "difference",
            "differences",
            "all ",
            "topics",
            "chapters",
            "exam",
            "key points",
            "list ",
        )
        word_count = len(q.split())
        if any(cue in q for cue in broad_cues) or word_count >= 12:
            target = 7
        elif word_count <= 5:
            target = 4
        else:
            target = TOP_K_RETRIEVAL

        if available_chunks > 0:
            return max(1, min(target, available_chunks))
        return target

    def ask_tutor(
        self,
        question: str,
        session_id: str,
        difficulty: str = "Auto",
        document_id: str | None = None,
        include_examples: bool = True,
        allow_general_context: bool = True,
        top_k: int | None = None,
        memory_context: str = "",
    ) -> dict[str, Any]:
        """Run end-to-end RAG: retrieve chunks, query Gemini, and persist chat history."""
        cleaned_question = (question or "").strip()
        if not cleaned_question:
            raise RAGServiceError("Please enter a question.")

        if document_id and not self.db.get_document_by_id(document_id):
            raise RAGServiceError("Selected study note was not found in your workspace.")

        available_chunks = self.chroma_service.count_chunks()
        if available_chunks == 0:
            raise RAGServiceError(
                "No study notes have been indexed yet. Please upload notes first on the Upload Notes page."
            )

        resolved_difficulty = infer_difficulty_from_prompt(
            cleaned_question,
            fallback="Intermediate" if difficulty in ("Auto", "") else difficulty,
        )
        resolved_top_k = (
            self.infer_auto_top_k(cleaned_question, available_chunks)
            if top_k is None
            else top_k
        )

        retrieved = self.retrieve_context(
            question=cleaned_question,
            document_id=document_id,
            top_k=resolved_top_k,
            total_chunks=available_chunks,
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
            difficulty=resolved_difficulty,
            include_examples=include_examples,
            allow_general_context=allow_general_context,
        )
        if memory_context.strip():
            prompt = f"{memory_context.strip()}\n\n{prompt}"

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
            "adapted_difficulty": resolved_difficulty,
        }
