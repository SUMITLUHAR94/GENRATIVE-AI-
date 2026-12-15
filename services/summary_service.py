"""AI Summary generation service grounded in uploaded study notes."""

from __future__ import annotations

from services.document_service import DocumentService
from services.gemini_service import GeminiService
from utils.prompts import build_summary_prompt


class SummaryServiceError(Exception):
    """Raised when summary generation fails."""


class SummaryService:
    """Generates tailored, note-grounded summaries using Gemini."""

    def __init__(
        self,
        document_service: DocumentService,
        gemini_service: GeminiService,
    ) -> None:
        self.document_service = document_service
        self.gemini_service = gemini_service

    def generate_summary(
        self,
        document_id: str,
        summary_type: str,
        difficulty: str = "Intermediate",
        include_definitions: bool = True,
        include_key_concepts: bool = True,
        include_keywords: bool = True,
        include_exam_points: bool = True,
        include_chapter_wise: bool = False,
    ) -> str:
        """Fetch uploaded document content and generate a grounded summary."""
        doc = self.document_service.db.get_document_by_id(document_id)
        if not doc:
            raise SummaryServiceError("Selected document was not found.")

        notes_content = self.document_service.get_document_content(document_id)
        if not notes_content:
            raise SummaryServiceError(
                f"No stored content found for '{doc['filename']}'. Please re-upload the note."
            )

        prompt = build_summary_prompt(
            document_name=doc["filename"],
            notes_content=notes_content,
            summary_type=summary_type,
            difficulty=difficulty,
            include_definitions=include_definitions,
            include_key_concepts=include_key_concepts,
            include_keywords=include_keywords,
            include_exam_points=include_exam_points,
            include_chapter_wise=include_chapter_wise,
        )
        return self.gemini_service.generate_text(prompt, temperature=0.25)
