"""Input and AI output validators for Study Buddy."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from config import ALLOWED_EXTENSIONS, MAX_UPLOAD_SIZE_BYTES, MAX_UPLOAD_SIZE_MB, QUIZ_DIFFICULTIES


class ValidationError(Exception):
    """Raised when user input or AI output fails validation."""


def validate_uploaded_file(filename: str, file_size: int) -> tuple[str, str]:
    """Validate uploaded filename extension and size; return (ext, file_type)."""
    if not filename or not filename.strip():
        raise ValidationError("Filename cannot be empty.")

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValidationError(f"Unsupported file type '{ext}'. Allowed types: {allowed}.")

    if file_size <= 0:
        raise ValidationError(f"File '{filename}' is empty (0 bytes).")

    if file_size > MAX_UPLOAD_SIZE_BYTES:
        raise ValidationError(
            f"File '{filename}' exceeds the maximum upload size of {MAX_UPLOAD_SIZE_MB} MB."
        )

    return ext, ext.lstrip(".").upper()


def extract_json_payload(raw_text: str) -> Any:
    """Extract and parse JSON from raw LLM text, stripping optional markdown fences."""
    if not raw_text or not raw_text.strip():
        raise ValidationError("AI returned an empty response instead of JSON.")

    text = raw_text.strip()
    # Strip ```json ... ``` or ``` ... ``` fences if present
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Attempt to locate the outermost array or object
        arr_start = text.find("[")
        arr_end = text.rfind("]")
        obj_start = text.find("{")
        obj_end = text.rfind("}")

        candidates: list[str] = []
        if arr_start != -1 and arr_end > arr_start:
            candidates.append(text[arr_start : arr_end + 1])
        if obj_start != -1 and obj_end > obj_start:
            candidates.append(text[obj_start : obj_end + 1])

        for candidate in candidates:
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                continue

        raise ValidationError("Failed to parse valid JSON from AI response.")


def validate_quiz_json(
    raw_payload: str | list[Any] | dict[str, Any],
    expected_count: int | None = None,
    default_difficulty: str = "Medium",
) -> list[dict[str, Any]]:
    """Validate and normalize MCQ quiz JSON output."""
    if isinstance(raw_payload, str):
        parsed = extract_json_payload(raw_payload)
    else:
        parsed = raw_payload

    if isinstance(parsed, dict) and "questions" in parsed:
        items = parsed["questions"]
    elif isinstance(parsed, list):
        items = parsed
    else:
        raise ValidationError("Quiz JSON must be a list of questions or an object with 'questions'.")

    if not isinstance(items, list) or not items:
        raise ValidationError("Quiz JSON contains no questions.")

    required_keys = ("A", "B", "C", "D")
    seen_questions: set[str] = set()
    validated: list[dict[str, Any]] = []

    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValidationError(f"Question {idx} is not a JSON object.")

        q_text = str(item.get("question", "")).strip()
        if not q_text:
            raise ValidationError(f"Question {idx} has empty question text.")

        norm_q = re.sub(r"\s+", " ", q_text.lower())
        if norm_q in seen_questions:
            continue
        seen_questions.add(norm_q)

        options = item.get("options")
        if not isinstance(options, dict):
            raise ValidationError(f"Question {idx} 'options' must be a dict with keys A, B, C, D.")

        normalized_options: dict[str, str] = {}
        for key in required_keys:
            val = str(options.get(key, "")).strip()
            if not val:
                raise ValidationError(f"Question {idx} is missing non-empty option '{key}'.")
            normalized_options[key] = val

        # Ensure options are distinct
        if len(set(v.lower() for v in normalized_options.values())) < 4:
            raise ValidationError(f"Question {idx} has duplicate answer options.")

        correct = str(item.get("correct_answer", "")).strip().upper()
        if correct not in required_keys:
            raise ValidationError(
                f"Question {idx} has invalid correct_answer '{correct}'. Must be A, B, C, or D."
            )

        explanation = str(item.get("explanation", "")).strip()
        if not explanation:
            raise ValidationError(f"Question {idx} is missing an explanation.")

        difficulty = str(item.get("difficulty", default_difficulty)).strip().title()
        if difficulty not in QUIZ_DIFFICULTIES:
            difficulty = default_difficulty

        validated.append(
            {
                "question": q_text,
                "options": normalized_options,
                "correct_answer": correct,
                "explanation": explanation,
                "difficulty": difficulty,
            }
        )

    if not validated:
        raise ValidationError("No valid unique questions found in quiz output.")

    if expected_count is not None and len(validated) < expected_count:
        raise ValidationError(
            f"Expected {expected_count} unique valid questions, but received {len(validated)}."
        )

    return validated[:expected_count] if expected_count else validated


def validate_api_key_format(api_key: str) -> bool:
    """Basic sanity check for a Gemini API key string."""
    cleaned = (api_key or "").strip()
    return len(cleaned) >= 20 and cleaned != "your_api_key_here" and " " not in cleaned
