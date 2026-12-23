"""AI Summary generation service grounded in uploaded study notes."""

from __future__ import annotations

from services.document_service import DocumentService
from services.gemini_service import GeminiService
from utils.prompts import (
    build_summary_prompt,
    infer_difficulty_from_prompt,
    infer_summary_sections_from_prompt,
    infer_summary_type_from_prompt,
)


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
        summary_type: str = "Auto",
        difficulty: str = "Auto",
        include_definitions: bool | None = None,
        include_key_concepts: bool | None = None,
        include_keywords: bool | None = None,
        include_exam_points: bool | None = None,
        include_chapter_wise: bool | None = None,
        user_prompt: str = "",
    ) -> str:
        """Fetch uploaded document content and generate a grounded summary."""
        resolved_summary_type = (
            infer_summary_type_from_prompt(user_prompt)
            if summary_type in ("Auto", "") or (user_prompt or "").strip()
            else summary_type
        )
        resolved_difficulty = (
            infer_difficulty_from_prompt(user_prompt)
            if difficulty in ("Auto", "") or (user_prompt or "").strip()
            else difficulty
        )
        inferred_sections = infer_summary_sections_from_prompt(user_prompt)
        has_prompt = bool((user_prompt or "").strip())
        resolved_sections = {
            key: (
                inferred_sections[key]
                if explicit_val is None or has_prompt
                else bool(explicit_val)
            )
            for key, explicit_val in (
                ("include_definitions", include_definitions),
                ("include_key_concepts", include_key_concepts),
                ("include_keywords", include_keywords),
                ("include_exam_points", include_exam_points),
                ("include_chapter_wise", include_chapter_wise),
            )
        }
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
            summary_type=resolved_summary_type,
            difficulty=resolved_difficulty,
            **resolved_sections,
            user_prompt=user_prompt,
        )
        return self.gemini_service.generate_text(prompt, temperature=0.25)
