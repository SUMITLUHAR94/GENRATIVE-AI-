"""Automatic MCQ quiz generation, validation, grading, and retake service."""

from __future__ import annotations

from typing import Any

from config import PASS_SCORE_PERCENTAGE
from database.db import DatabaseManager
from services.document_service import DocumentService
from services.gemini_service import GeminiService
from utils.prompts import build_quiz_prompt, infer_difficulty_from_prompt
from utils.validators import ValidationError, validate_quiz_json


class QuizServiceError(Exception):
    """Raised when quiz generation or grading fails."""


class QuizService:
    """Generates validated MCQ quizzes from notes and records results in SQLite."""

    def __init__(
        self,
        db: DatabaseManager,
        document_service: DocumentService,
        gemini_service: GeminiService,
    ) -> None:
        self.db = db
        self.document_service = document_service
        self.gemini_service = gemini_service

    def generate_quiz(
        self,
        document_id: str,
        quiz_difficulty: str = "Medium",
        global_difficulty: str = "Auto",
        num_questions: int = 5,
        max_retries: int = 3,
        user_prompt: str = "",
    ) -> dict[str, Any]:
        """Generate, validate, and persist a new MCQ quiz from the selected note."""
        resolved_difficulty = (
            infer_difficulty_from_prompt(user_prompt)
            if global_difficulty in ("Auto", "") or (user_prompt or "").strip()
            else global_difficulty
        )
        doc = self.document_service.db.get_document_by_id(document_id)
        if not doc:
            raise QuizServiceError("Selected document was not found.")

        notes_content = self.document_service.get_document_content(document_id)
        if not notes_content:
            raise QuizServiceError(
                f"No stored text found for '{doc['filename']}'. Cannot generate quiz."
            )

        prompt = build_quiz_prompt(
            document_name=doc["filename"],
            notes_content=notes_content,
            quiz_difficulty=quiz_difficulty,
            global_difficulty=resolved_difficulty,
            num_questions=num_questions,
            user_prompt=user_prompt,
        )

        last_error: Exception | None = None
        questions: list[dict[str, Any]] | None = None

        for attempt in range(1, max_retries + 1):
            try:
                raw_json = self.gemini_service.generate_json(prompt, temperature=0.2)
                questions = validate_quiz_json(
                    raw_json,
                    expected_count=num_questions,
                    default_difficulty=quiz_difficulty,
                )
                break
            except ValidationError as exc:
                last_error = exc
                if attempt == max_retries:
                    break

        if not questions:
            raise QuizServiceError(
                f"Failed to generate valid quiz JSON after {max_retries} attempt(s): {last_error}"
            )

        quiz_name = f"{doc['filename']} ({quiz_difficulty} - {len(questions)}Q)"
        quiz_id = self.db.create_quiz(
            quiz_name=quiz_name,
            document_id=document_id,
            difficulty=quiz_difficulty,
            questions=questions,
        )

        return {
            "quiz_id": quiz_id,
            "quiz_name": quiz_name,
            "document_id": document_id,
            "document_name": doc["filename"],
            "difficulty": quiz_difficulty,
            "total_questions": len(questions),
            "questions": questions,
        }

    def create_retake_quiz(
        self,
        source_quiz: dict[str, Any],
        questions_subset: list[dict[str, Any]],
        label: str = "Retake",
    ) -> dict[str, Any]:
        """Create a persisted retake quiz (full or incorrect-questions-only)."""
        if not questions_subset:
            raise QuizServiceError("No questions available for retake.")

        quiz_name = f"{source_quiz['document_name']} ({label} - {len(questions_subset)}Q)"
        quiz_id = self.db.create_quiz(
            quiz_name=quiz_name,
            document_id=source_quiz["document_id"],
            difficulty=source_quiz["difficulty"],
            questions=questions_subset,
        )
        return {
            "quiz_id": quiz_id,
            "quiz_name": quiz_name,
            "document_id": source_quiz["document_id"],
            "document_name": source_quiz["document_name"],
            "difficulty": source_quiz["difficulty"],
            "total_questions": len(questions_subset),
            "questions": questions_subset,
        }

    def grade_and_save_quiz(
        self,
        quiz_id: str,
        questions: list[dict[str, Any]],
        user_answers: dict[int, str],
    ) -> dict[str, Any]:
        """Grade user answers against quiz answer keys and store in SQLite."""
        total = len(questions)
        if total == 0:
            raise QuizServiceError("Cannot grade an empty quiz.")

        correct_count = 0
        answer_records: list[dict[str, Any]] = []
        detailed_review: list[dict[str, Any]] = []

        for idx, q in enumerate(questions):
            selected = str(user_answers.get(idx, "")).strip().upper() or "NONE"
            correct = str(q["correct_answer"]).strip().upper()
            is_correct = selected == correct
            if is_correct:
                correct_count += 1

            answer_records.append(
                {
                    "question_id": idx,
                    "selected_answer": selected,
                    "correct_answer": correct,
                    "is_correct": is_correct,
                }
            )
            detailed_review.append(
                {
                    "question_index": idx,
                    "question": q["question"],
                    "options": q["options"],
                    "selected_answer": selected,
                    "correct_answer": correct,
                    "is_correct": is_correct,
                    "explanation": q["explanation"],
                    "difficulty": q.get("difficulty", "Medium"),
                    "raw_question": q,
                }
            )

        wrong_count = total - correct_count
        score_pct = round((correct_count / total) * 100.0, 2)
        passed = score_pct >= PASS_SCORE_PERCENTAGE

        result_id = self.db.save_quiz_result(
            quiz_id=quiz_id,
            total_questions=total,
            correct_answers=correct_count,
            wrong_answers=wrong_count,
            score_percentage=score_pct,
            answer_records=answer_records,
        )

        return {
            "result_id": result_id,
            "quiz_id": quiz_id,
            "total_questions": total,
            "correct_answers": correct_count,
            "wrong_answers": wrong_count,
            "score_percentage": score_pct,
            "passed": passed,
            "review": detailed_review,
        }
