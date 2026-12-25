"""AI Memory & multilingual personalization service for SDA: Study & Discovery AI.

Captures user learning preferences, thinking patterns, goals, and language signals
(zero extra LLM latency) and builds a structured memory + multilingual instruction
block injected into Discovery, AI Tutor, Summary, and Quiz prompts.
"""

from __future__ import annotations

import re
from typing import Any

from database.db import DatabaseManager

_SCRIPT_LANGS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[\u0A80-\u0AFF]{2,}"), "Gujarati"),
    (re.compile(r"[\u0900-\u097F]{2,}"), "Hindi"),
    (re.compile(r"[\u0B80-\u0BFF]{2,}"), "Tamil"),
    (re.compile(r"[\u0C00-\u0C7F]{2,}"), "Telugu"),
    (re.compile(r"[\u0980-\u09FF]{2,}"), "Bengali"),
    (re.compile(r"[\u0A00-\u0A7F]{2,}"), "Punjabi"),
    (re.compile(r"[\u0C80-\u0CFF]{2,}"), "Kannada"),
    (re.compile(r"[\u0D00-\u0D7F]{2,}"), "Malayalam"),
    (re.compile(r"[\u0600-\u06FF]{2,}"), "Arabic"),
    (re.compile(r"[\u4E00-\u9FFF]{2,}"), "Chinese"),
    (re.compile(r"[\u3040-\u30FF]{2,}"), "Japanese"),
    (re.compile(r"[\uAC00-\uD7AF]{2,}"), "Korean"),
]

_PREF_PATTERNS: list[tuple[re.Pattern[str], str, str, str]] = [
    (re.compile(r"\b(remember that|note that|always remember)\s+(.{6,160})", re.I), "behavior", "Explicit Preference", ""),
    (re.compile(r"\b(step[- ]by[- ]step|detailed steps|one step at a time)\b", re.I), "thinking", "Step-by-Step Thinker", "User prefers structured step-by-step explanations with clear reasoning."),
    (re.compile(r"\b(short answer|keep it brief|concise|tl;?dr|in short|bullet points)\b", re.I), "behavior", "Concise Style", "User prefers concise, easy-to-scan bullet-point answers."),
    (re.compile(r"\b(with examples?|real[- ]world example|analogy|analogies|like i'?m a beginner|eli5)\b", re.I), "thinking", "Example-Driven Learner", "User understands concepts best through simple analogies and real-world examples."),
    (re.compile(r"\b(preparing for|studying for)\s+(jee|neet|upsc|gate|cat|sat|gre|board exam|semester exam|finals)\b", re.I), "goal", "Exam Goal", ""),
    (re.compile(r"\b(in hinglish|hinglish me|roman hindi)\b", re.I), "language", "Language Preference", "User likes Hinglish (Hindi written in English script) explanations when appropriate."),
    (re.compile(r"\b(in gujarati|gujarati ma|gujarati mein)\b", re.I), "language", "Language Preference", "User prefers accurate explanations in Gujarati."),
    (re.compile(r"\b(in hindi|hindi mein|hindi me)\b", re.I), "language", "Language Preference", "User prefers accurate explanations in Hindi."),
    (re.compile(r"\b(in marathi|in tamil|in telugu|in bengali|in spanish|in french)\b", re.I), "language", "Language Preference", ""),
]


def detect_script_language(text: str) -> str:
    """Detect non-Latin script language from user input text."""
    sample = str(text or "")
    for pat, lang in _SCRIPT_LANGS:
        if pat.search(sample):
            return lang
    return ""


LANGUAGE_CATALOG: list[dict[str, str]] = [
    {"code": "en", "name": "English", "native": "English", "match": "english"},
    {"code": "gu", "name": "Gujarati", "native": "ગુજરાતી", "match": "gujarati"},
    {"code": "hi", "name": "Hindi", "native": "हिन्दी", "match": "hindi"},
    {"code": "mr", "name": "Marathi", "native": "मराठी", "match": "marathi"},
    {"code": "ta", "name": "Tamil", "native": "தமிழ்", "match": "tamil"},
    {"code": "bn", "name": "Bengali", "native": "বাংলা", "match": "bengali"},
    {"code": "es", "name": "Spanish", "native": "Español", "match": "spanish"},
    {"code": "fr", "name": "French", "native": "Français", "match": "french"},
]
ALLOWED_UI_LANGS = {item["code"] for item in LANGUAGE_CATALOG}
_LANG_BY_CODE = {item["code"]: item for item in LANGUAGE_CATALOG}


def get_recommended_languages(db: DatabaseManager, limit: int = 4) -> list[dict[str, Any]]:
    """Recommend 3–4 languages dynamically based on the user's AI memories and uploaded notes."""
    memories = db.list_memories(active_only=False, limit=60)
    docs = db.list_documents(limit=20)
    corpus = " ".join(
        [str(m.get("title") or "") + " " + str(m.get("content") or "") for m in memories]
        + [str(d.get("filename") or "") for d in docs]
    ).lower()

    detected_order: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in LANGUAGE_CATALOG:
        code = item["code"]
        if item["match"] in corpus or item["native"] in corpus:
            detected_order.append((code, "From your memories & notes"))
            seen.add(code)

    # Also detect scripts directly from saved memories
    mem_text = " ".join(str(m.get("content") or "") for m in memories)
    for pat, lang_name in _SCRIPT_LANGS:
        if pat.search(mem_text):
            for item in LANGUAGE_CATALOG:
                if item["name"].lower() == lang_name.lower() and item["code"] not in seen:
                    detected_order.append((item["code"], "From your memories"))
                    seen.add(item["code"])

    # Fill up to `limit` with sensible defaults (English, Gujarati, Hindi, Marathi)
    for fallback_code in ("en", "gu", "hi", "mr"):
        if len(detected_order) >= limit:
            break
        if fallback_code not in seen:
            detected_order.append((fallback_code, "Recommended"))
            seen.add(fallback_code)

    out: list[dict[str, Any]] = []
    for code, reason in detected_order[:max(3, min(4, limit))]:
        meta = _LANG_BY_CODE[code]
        out.append(
            {
                "code": code,
                "name": meta["name"],
                "native": meta["native"],
                "reason": reason,
                "from_memory": "memories" in reason.lower(),
            }
        )
    return out


def build_memory_prompt_block(db: DatabaseManager, limit: int = 12, preferred_lang: str = "") -> str:
    """Return a concise personalization + strict multilingual grammar block for AI prompts."""
    memories = db.list_memories(active_only=True, limit=limit)
    lang_code = (preferred_lang or db.get_setting("preferred_language", "") or "").strip().lower()
    lang_meta = _LANG_BY_CODE.get(lang_code)
    lines = [
        "AI Personalization & Multilingual Grammar Rule:",
        "- Understand input in any language (English, Gujarati, Hindi, Marathi, Tamil, Telugu, Bengali, Spanish, French, Arabic, Hinglish, etc.).",
        "- Always write with accurate native grammar, spelling, proper script/conjuncts, punctuation, and clean well-formatted Markdown (headings, bold terms, bullets).",
    ]
    if lang_meta and lang_code != "en":
        lines.append(
            f"- The user's preferred app language is **{lang_meta['name']} ({lang_meta['native']})**. "
            f"When appropriate (unless the user prompt or uploaded document explicitly uses another language), write accurately in {lang_meta['name']}."
        )
    if memories:
        lines.append("User Memories (behavior, thinking style, language & goals):")
        for mem in memories:
            cat = str(mem.get("category") or "behavior").capitalize()
            title = str(mem.get("title") or "").strip()
            content = str(mem.get("content") or "").strip()
            if not content:
                continue
            prefix = f"[{cat}] {title}: " if title else f"[{cat}] "
            lines.append(f"- {prefix}{content}")
    return "\n".join(lines)


def observe_user_message(db: DatabaseManager, text: str) -> list[dict[str, Any]]:
    """Lightweight zero-latency heuristic observer that saves useful user behavior memories."""
    raw = str(text or "").strip()
    if len(raw) < 4:
        return []

    # Check if user explicitly turned off auto-memory
    pref = db.get_setting("auto_memory_enabled", "1")
    if str(pref).strip().lower() in ("0", "false", "off", "no"):
        return []

    existing = db.list_memories(active_only=False, limit=100)
    existing_norm = {str(m.get("content") or "").strip().lower() for m in existing}
    saved: list[dict[str, Any]] = []

    def _maybe_save(category: str, title: str, content: str) -> None:
        cleaned = content.strip()[:260]
        if not cleaned or cleaned.lower() in existing_norm:
            return
        # Cap auto-memories so the panel stays clean and relevant
        auto_count = sum(1 for m in existing if m.get("source") == "auto")
        if auto_count >= 25 and title != "Explicit Preference":
            return
        row = db.add_memory(content=cleaned, category=category, title=title, source="auto")
        if row:
            existing.append(row)
            existing_norm.add(cleaned.lower())
            saved.append(row)

    script_lang = detect_script_language(raw)
    if script_lang:
        _maybe_save(
            "language",
            f"Uses {script_lang}",
            f"User often communicates in {script_lang}; provide accurate, natural replies in {script_lang} when prompted in it.",
        )

    for pattern, category, title, template in _PREF_PATTERNS:
        m = pattern.search(raw)
        if not m:
            continue
        if template:
            _maybe_save(category, title, template)
        elif title == "Explicit Preference":
            fact = m.group(2).strip(" .")
            if len(fact) >= 6:
                _maybe_save(category, title, fact)
        elif title == "Exam Goal":
            exam = m.group(2).upper()
            _maybe_save(category, f"{exam} Preparation", f"User is actively preparing for {exam} exams; emphasize high-yield concepts and exam-style practice.")
        else:
            phrase = m.group(0).strip()
            _maybe_save(category, title, f"User asked for answers {phrase}.")

    return saved
