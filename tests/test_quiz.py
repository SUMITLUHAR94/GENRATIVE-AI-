"""Automated tests for MCQ JSON validation, retry logic, grading, and analytics."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from database.db import DatabaseManager
from services.analytics_service import AnalyticsService
from services.quiz_service import QuizService, QuizServiceError
from utils.validators import ValidationError, validate_quiz_json


SAMPLE_QUESTIONS = [
    {
        "question": "What does CPU stand for?",
        "options": {
            "A": "Central Processing Unit",
            "B": "Computer Personal Unit",
            "C": "Central Program Utility",
            "D": "Core Processing Unit",
        },
        "correct_answer": "A",
        "explanation": "CPU stands for Central Processing Unit.",
        "difficulty": "Easy",
    },
    {
        "question": "Which memory is volatile?",
        "options": {
            "A": "ROM",
            "B": "SSD",
            "C": "RAM",
            "D": "Hard Disk",
        },
        "correct_answer": "C",
        "explanation": "RAM loses its contents when power is turned off.",
        "difficulty": "Easy",
    },
]


def test_validate_quiz_json_valid_and_invalid():
    raw_fenced = f"```json\n{json.dumps(SAMPLE_QUESTIONS)}\n```"
    parsed = validate_quiz_json(raw_fenced, expected_count=2)
    assert len(parsed) == 2
    assert parsed[0]["correct_answer"] == "A"

    # Invalid correct_answer
    bad_payload = [
        {
            "question": "Bad question?",
            "options": {"A": "1", "B": "2", "C": "3", "D": "4"},
            "correct_answer": "E",
            "explanation": "Invalid key",
        }
    ]
    with pytest.raises(ValidationError):
        validate_quiz_json(bad_payload)


def test_quiz_generation_retries_and_grading(tmp_path: Path):
    db = DatabaseManager(tmp_path / "quiz.db")
    doc = db.insert_document(
        doc_id="doc-1",
        filename="hardware.txt",
        file_hash="abc123",
        file_size=100,
        file_type="TXT",
        page_count=1,
        chunk_count=1,
    )

    mock_doc_svc = MagicMock()
    mock_doc_svc.db = db
    mock_doc_svc.get_document_content.return_value = "CPU is Central Processing Unit. RAM is volatile."

    mock_gemini = MagicMock()
    # First attempt invalid JSON, second attempt valid JSON
    mock_gemini.generate_json.side_effect = [
        "NOT VALID JSON",
        json.dumps(SAMPLE_QUESTIONS),
    ]

    quiz_svc = QuizService(db=db, document_service=mock_doc_svc, gemini_service=mock_gemini)
    quiz = quiz_svc.generate_quiz(
        document_id=doc["id"],
        quiz_difficulty="Easy",
        global_difficulty="Beginner",
        num_questions=2,
        max_retries=3,
    )
    assert quiz["total_questions"] == 2
    assert mock_gemini.generate_json.call_count == 2

    # Grade: 1 correct, 1 wrong -> 50%
    result = quiz_svc.grade_and_save_quiz(
        quiz_id=quiz["quiz_id"],
        questions=quiz["questions"],
        user_answers={0: "A", 1: "A"},
    )
    assert result["correct_answers"] == 1
    assert result["wrong_answers"] == 1
    assert result["score_percentage"] == 50.0
    assert result["passed"] is False

    # Analytics & weak topic detection
    analytics = AnalyticsService(db).get_performance_analytics()
    assert analytics["summary"]["total_quizzes"] == 1
    assert len(analytics["weak_topics"]) == 1
    assert analytics["weak_topics"][0]["topic"] == "hardware.txt"

    # Retake incorrect only
    wrong_qs = [item["raw_question"] for item in result["review"] if not item["is_correct"]]
    retake = quiz_svc.create_retake_quiz(
        source_quiz={"quiz_id": quiz["quiz_id"], "document_id": doc["id"], "document_name": "hardware.txt", "difficulty": "Easy"},
        questions_subset=wrong_qs,
        label="Incorrect Retry",
    )
    assert retake["total_questions"] == 1

    # Exhausting retries raises QuizServiceError
    mock_gemini.generate_json.side_effect = ["bad", "bad", "bad"]
    with pytest.raises(QuizServiceError):
        quiz_svc.generate_quiz(document_id=doc["id"], num_questions=2, max_retries=3)
