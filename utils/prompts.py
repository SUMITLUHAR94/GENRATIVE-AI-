"""Prompt templates for Summary, MCQ Quiz, and RAG AI Tutor."""

from __future__ import annotations

import re

DIFFICULTY_GUIDANCE = {
    "Beginner": (
        "Use simple, clear, student-friendly language. Avoid unexplained jargon, "
        "define technical terms gently, and include intuitive real-world analogies."
    ),
    "Intermediate": (
        "Use balanced academic language suitable for college/undergraduate students. "
        "Explain core principles, mechanisms, and relationships clearly."
    ),
    "Advanced": (
        "Use rigorous, technical, exam-ready depth. Emphasize edge cases, formal "
        "definitions, nuances, trade-offs, and analytical synthesis."
    ),
}

_BEGINNER_TERMS = (
    "beginner",
    "simple",
    "simply",
    "easy",
    "easier",
    "basic",
    "basics",
    "eli5",
    "explain like",
    "from scratch",
    "step by step",
    "no jargon",
    "layman",
    "kid",
    "kids",
    "intro",
    "introductory",
    "new to",
    "saral",
    "asan",
    "aasan",
    "aasani",
    "sahelu",
    "sarkhu",
    "सरल",
    "आसान",
    "आसानी",
    "शुरुआती",
    "बेसिक",
    "સરળ",
    "સહેલું",
    "સહેલાઈ",
    "મૂળભૂત",
)

_ADVANCED_TERMS = (
    "advanced",
    "rigorous",
    "proof",
    "proofs",
    "derive",
    "derivation",
    "in-depth",
    "in depth",
    "deep dive",
    "edge case",
    "edge cases",
    "technical",
    "formal",
    "complex",
    "hard",
    "harder",
    "expert",
    "graduate",
    "research",
    "mathematical",
    "trade-off",
    "tradeoff",
    "kathin",
    "gehrai",
    "mushkil",
    "agharu",
    "undaan",
    "कठिन",
    "गहराई",
    "गहरा",
    "तकनीकी",
    "અઘરું",
    "ઊંડાણ",
    "ટેકનિકલ",
)


def infer_difficulty_from_prompt(prompt_text: str | None, fallback: str = "Intermediate") -> str:
    """Infer Beginner / Intermediate / Advanced learning depth from any-language prompts."""
    text = re.sub(r"\s+", " ", (prompt_text or "").strip().lower())
    if not text:
        return fallback if fallback in DIFFICULTY_GUIDANCE else "Intermediate"

    if any(term in text for term in _BEGINNER_TERMS):
        return "Beginner"
    if any(term in text for term in _ADVANCED_TERMS):
        return "Advanced"
    if any(
        term in text
        for term in ("intermediate", "moderate", "balanced", "madhyam", "मध्यम", "संतुलित", "મધ્યમ", "સંતુલિત")
    ):
        return "Intermediate"
    return fallback if fallback in DIFFICULTY_GUIDANCE else "Intermediate"

SUMMARY_TYPE_GUIDANCE = {
    "Short Summary": "Write a concise high-level overview in 2-3 short paragraphs (approx. 150-220 words).",
    "Medium Summary": "Write a well-structured summary covering all main sections and ideas (approx. 350-500 words).",
    "Detailed Summary": "Write a thorough, comprehensive explanation covering every major topic and subtopic in the notes.",
    "Bullet Point Summary": "Present the entire summary as clean, scannable hierarchical bullet points grouped by topic.",
    "Exam-Oriented Summary": (
        "Structure the summary specifically for exam revision: high-yield facts, formulas/rules, "
        "common pitfalls, compare-and-contrast points, and likely exam questions."
    ),
}

def _compile_multilingual_pattern(
    ascii_terms: tuple[str, ...],
    unicode_terms: tuple[str, ...] = (),
) -> re.Pattern[str]:
    """Compile a regex protecting ASCII tokens with word boundaries while matching Indic scripts directly."""
    parts: list[str] = []
    if ascii_terms:
        parts.append(r"(?:tl;dr|\b(?:" + "|".join(ascii_terms) + r")\b)")
    if unicode_terms:
        parts.append("(?:" + "|".join(re.escape(t) for t in unicode_terms) + ")")
    return re.compile("|".join(parts))


_SUMMARY_STYLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Exam-Oriented Summary",
        _compile_multilingual_pattern(
            (
                "exam",
                "exams",
                "exam-oriented",
                "viva",
                "revision",
                "revise",
                "test prep",
                "cheat ?sheet",
                "important questions?",
                "likely questions?",
                "high[- ]yield",
                "pitfalls?",
                "past papers?",
                "pariksha",
                "imtehan",
                "parixa",
            ),
            ("परीक्षा", "इम्तिहान", "रिवीजन", "महत्वपूर्ण प्रश्न", "પરીક્ષા", "રિવિઝન", "આઈએમપી", "મહત્વના પ્રશ્નો"),
        ),
    ),
    (
        "Bullet Point Summary",
        _compile_multilingual_pattern(
            (
                "bullets?",
                "bulleted",
                "bullet[- ]?points?",
                "point[- ]?wise",
                "key takeaways",
                "in points",
                "numbered points",
                "key points",
                "points me",
                "mudda",
                "muddassar",
            ),
            ("बुलेट", "बिंदु", "पॉइंट", "મુદ્દા", "પોઇન્ટ", "બુલેટ", "મુદ્દાસર"),
        ),
    ),
    (
        "Short Summary",
        _compile_multilingual_pattern(
            (
                "short",
                "brief",
                "concise",
                "quick",
                "tldr",
                "overview",
                "one paragraph",
                "few lines",
                "mini summary",
                "in short",
                "snapshot",
                "chhota",
                "chota",
                "sankshipt",
                "tunku",
                "tunko",
                "tukma",
                "tunkma",
            ),
            ("छोटा", "संक्षिप्त", "संक्षेप", "कम शब्दों", "ટૂંક", "ટૂંકો", "ટૂંકું", "સંક્ષિપ્ત", "ઝડપી"),
        ),
    ),
    (
        "Detailed Summary",
        _compile_multilingual_pattern(
            (
                "detailed",
                "details?",
                "in[- ]depth",
                "thorough",
                "comprehensive",
                "deep dive",
                "elaborate",
                "extensive",
                "complete summary",
                "full summary",
                "everything",
                "step[- ]by[- ]step",
                "vistar",
                "vistrit",
                "vigatvar",
                "poora",
                "aakhu",
            ),
            ("विस्तृत", "विस्तार", "डिटेल", "पूरा", "संपूर्ण", "વિગતવાર", "વિસ્તૃત", "ઊંડાણ", "સંપૂર્ણ", "આખું"),
        ),
    ),
    (
        "Medium Summary",
        _compile_multilingual_pattern(
            ("medium", "moderate", "balanced", "standard", "normal", "regular", "madhyam"),
            ("मध्यम", "संतुलित", "મધ્યમ", "સંતુલિત"),
        ),
    ),
)


def infer_summary_type_from_prompt(prompt_text: str | None, fallback: str = "Medium Summary") -> str:
    """Infer the summary style automatically from cues in any-language prompts."""
    default_style = fallback if fallback in SUMMARY_TYPE_GUIDANCE else "Medium Summary"
    text = re.sub(r"\s+", " ", (prompt_text or "").strip().lower())
    if not text:
        return default_style

    for style_name, pattern in _SUMMARY_STYLE_PATTERNS:
        if pattern.search(text):
            return style_name
    return default_style


_DEFAULT_SUMMARY_SECTIONS: dict[str, bool] = {
    "include_definitions": True,
    "include_key_concepts": True,
    "include_keywords": True,
    "include_exam_points": True,
    "include_chapter_wise": False,
}

SUMMARY_SECTION_LABELS: tuple[tuple[str, str], ...] = (
    ("include_definitions", "Definitions"),
    ("include_key_concepts", "Key Concepts"),
    ("include_keywords", "Keywords"),
    ("include_exam_points", "Exam Points"),
    ("include_chapter_wise", "Chapter-wise"),
)

_SUMMARY_SECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "include_definitions",
        _compile_multilingual_pattern(
            ("definitions?", "define", "glossary", "terminology", "paribhasha", "vyakhya"),
            ("परिभाषा", "व्याख्या", "વ્યાખ્યા", "પરિભાષા"),
        ),
    ),
    (
        "include_key_concepts",
        _compile_multilingual_pattern(
            ("key concepts?", "concepts?", "core ideas?", "main ideas?", "principles?", "avdharna", "khyal", "siddhant"),
            ("अवधारणा", "संकल्पना", "मुख्य विचार", "ખ્યાલ", "સિદ્ધાંત", "મુખ્ય બાબત"),
        ),
    ),
    (
        "include_keywords",
        _compile_multilingual_pattern(
            ("keywords?", "key words?", "key terms?", "vocab(?:ulary)?", "shabd"),
            ("कीवर्ड", "मुख्य शब्द", "શબ્દ", "શબ્દો", "શબ્દસૂચિ"),
        ),
    ),
    (
        "include_exam_points",
        _compile_multilingual_pattern(
            (
                "exam points?",
                "exam tips?",
                "exam",
                "exams",
                "exam-oriented",
                "viva",
                "revision",
                "revise",
                "important questions?",
                "likely questions?",
                "high[- ]yield",
                "pitfalls?",
                "cheat ?sheet",
                "pariksha",
                "parixa",
            ),
            ("परीक्षा", "अहम बिंदु", "महत्वपूर्ण बिंदु", "પરીક્ષા", "મહત્વના મુદ્દા", "આઈએમપી"),
        ),
    ),
    (
        "include_chapter_wise",
        _compile_multilingual_pattern(
            (
                "chapter[- ]?wise",
                "chapterwise",
                "chapters?",
                "by chapter",
                "chapter by chapter",
                "section[- ]?wise",
                "by section",
                "section by section",
                "unit[- ]?wise",
                "module[- ]?wise",
                "topic[- ]?wise",
                "sequentially",
                "adhyay",
                "prakaran",
            ),
            ("अध्याय", "पाठ अनुसार", "भाग अनुसार", "प्रकरण", "પ્રકરણ", "ચેપ્ટર", "ભાગ મુજબ", "પ્રકરણવાર"),
        ),
    ),
)

_NEGATIVE_CLAUSE_RE = re.compile(
    r"(?:\b(?:no|without|exclude|excluding|skip|omit|avoid|bina|vagar|sivay)\b|बिना|वगर|सिवाय|छोड़कर|વગર|સિવાય|નહીં)([^.,;!\n]+)"
)
_POST_NEGATIVE_WORDS = r"(?:के बिना|बिना|छोड़कर|मत|नहीं|वगर|વગર|સિવાય|નહીં|\b(?:ke bina|bina|vagar|sivay)\b)"
_EXCLUSIVE_SECTION_RE = _compile_multilingual_pattern(
    ("only", "just", "strictly", "exclusively", "sirf", "keval", "fakt", "matra"),
    ("सिर्फ", "केवल", "मात्र", "માત્ર", "ફક્ત"),
)


def infer_summary_sections_from_prompt(prompt_text: str | None) -> dict[str, bool]:
    """Infer Additional Study Sections automatically from cues in any-language prompts."""
    sections = dict(_DEFAULT_SUMMARY_SECTIONS)
    text = re.sub(r"\s+", " ", (prompt_text or "").strip().lower())
    if not text:
        return sections

    excluded: set[str] = set()
    cleaned_text = text

    for key, pattern in _SUMMARY_SECTION_PATTERNS:
        post_re = re.compile(rf"(?:{pattern.pattern})\s+{_POST_NEGATIVE_WORDS}")
        if post_re.search(cleaned_text):
            excluded.add(key)
            cleaned_text = post_re.sub(" ", cleaned_text)

    for neg_match in _NEGATIVE_CLAUSE_RE.finditer(cleaned_text):
        clause = neg_match.group(1)
        for key, pattern in _SUMMARY_SECTION_PATTERNS:
            if pattern.search(clause):
                excluded.add(key)

    cleaned_text = _NEGATIVE_CLAUSE_RE.sub(" ", cleaned_text)
    mentioned: set[str] = {
        key for key, pattern in _SUMMARY_SECTION_PATTERNS if pattern.search(cleaned_text)
    }

    if mentioned and _EXCLUSIVE_SECTION_RE.search(cleaned_text):
        return {key: (key in mentioned and key not in excluded) for key in _DEFAULT_SUMMARY_SECTIONS}

    for key in mentioned:
        sections[key] = True
    for key in excluded:
        sections[key] = False
    return sections


_SCRIPT_RANGES = (
    ("Devanagari (Hindi / Marathi)", 0x0900, 0x097F),
    ("Gujarati", 0x0A80, 0x0AFF),
    ("Bengali", 0x0980, 0x09FF),
    ("Gurmukhi (Punjabi)", 0x0A00, 0x0A7F),
    ("Tamil", 0x0B80, 0x0BFF),
    ("Telugu", 0x0C00, 0x0C7F),
    ("Kannada", 0x0C80, 0x0CFF),
    ("Malayalam", 0x0D00, 0x0D7F),
    ("Arabic / Urdu", 0x0600, 0x06FF),
    ("Cyrillic", 0x0400, 0x04FF),
    ("Chinese", 0x4E00, 0x9FFF),
    ("Japanese", 0x3040, 0x30FF),
    ("Korean", 0xAC00, 0xD7AF),
)


def detect_document_language_hint(text: str) -> str:
    """Return a detected non-ASCII script hint by sampling start, middle, and end of text."""
    full = text or ""
    if not full.strip():
        return ""
    if len(full) <= 18000:
        sample = full
    else:
        chunk = 6000
        mid = max(0, (len(full) - chunk) // 2)
        sample = f"{full[:chunk]}\n{full[mid:mid + chunk]}\n{full[-chunk:]}"

    counts: dict[str, int] = {}
    for ch in sample:
        code = ord(ch)
        if code < 0x0300:
            continue
        for label, lo, hi in _SCRIPT_RANGES:
            if lo <= code <= hi:
                counts[label] = counts.get(label, 0) + 1
                break
    if not counts:
        return ""
    top_label, top_count = max(counts.items(), key=lambda kv: kv[1])
    return top_label if top_count >= 5 else ""


_OUTPUT_LANG_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Gujarati", _compile_multilingual_pattern(("gujarati", "gujrati", "gujlish"), ("ગુજરાતી", "ગુજરાતીમાં"))),
    ("Hindi", _compile_multilingual_pattern(("hindi", "hinglish"), ("हिंदी", "हिन्दी", "हिंदी में", "हिन्दी में"))),
    ("Marathi", _compile_multilingual_pattern(("marathi",), ("मराठी",))),
    ("Bengali", _compile_multilingual_pattern(("bengali", "bangla"), ("বাংলা",))),
    ("Tamil", _compile_multilingual_pattern(("tamil",), ("தமிழ்",))),
    ("Telugu", _compile_multilingual_pattern(("telugu",), ("తెలుగు",))),
    ("Punjabi", _compile_multilingual_pattern(("punjabi",), ("ਪੰਜਾਬੀ",))),
)

_EXPLICIT_ENGLISH_REQUEST_RE = re.compile(
    r"(?:"
    r"(?:in|into|to|using)\s+(?:the\s+)?(?:english|angreji)\b"
    r"|\b(?:english|angreji)\s+(?:summary|version|translation|output|response|answer|explanation|me|mein|ma|mai|lo|la)\b"
    r"|\b(?:translate|convert|explain|summarize|summarise|write|give|answer|reply|respond)\b[^.!?\n]{0,28}\b(?:in|into|to)\s+(?:the\s+)?(?:english|angreji)\b"
    r"|(?:अंग्रेजी|अंग्रेज़ी|અંગ્રેજી)"
    r")",
    re.IGNORECASE,
)

_NEGATED_ENGLISH_RE = re.compile(
    r"\b(?:not|don['’]?t|do\s+not|never|no|without)\b[^.!?\n]{0,25}\b(?:english|angreji)\b",
    re.IGNORECASE,
)


def infer_requested_output_language(prompt_text: str | None) -> str:
    """Detect an explicit response language requested or used by the student prompt.

    Short English instructions like "short exam summary" or "bullet points" return ""
    so that the uploaded PDF's own language is always preserved by default.
    """
    text = (prompt_text or "").strip()
    if not text:
        return ""

    counts: dict[str, int] = {}
    for ch in text[:1500]:
        code = ord(ch)
        if code < 0x0300:
            continue
        for label, lo, hi in _SCRIPT_RANGES:
            if lo <= code <= hi:
                counts[label] = counts.get(label, 0) + 1
                break
    if counts:
        top_label, top_count = max(counts.items(), key=lambda kv: kv[1])
        if top_count >= 3:
            if "Gujarati" in top_label:
                return "Gujarati"
            if "Devanagari" in top_label:
                return "Hindi"
            return top_label

    lowered = re.sub(r"\s+", " ", text.lower())
    for lang_label, pattern in _OUTPUT_LANG_PATTERNS:
        if pattern.search(lowered):
            return lang_label

    cleaned_for_en = _NEGATED_ENGLISH_RE.sub(" ", lowered)
    if _EXPLICIT_ENGLISH_REQUEST_RE.search(cleaned_for_en):
        return "English"
    return ""


def _resolve_target_language_label(lang_hint: str) -> str:
    if not lang_hint:
        return ""
    if "Devanagari" in lang_hint:
        return "the exact Devanagari language used in the notes (Hindi if the notes are in Hindi, or Marathi if the notes are in Marathi)"
    return lang_hint


def build_multilingual_prompt_rule(user_prompt: str | None = "", notes_content: str = "") -> str:
    """Return consistent multilingual understanding + strict output language guidance."""
    requested = infer_requested_output_language(user_prompt)
    lang_hint = detect_document_language_hint(notes_content)
    if requested:
        return (
            "MULTILINGUAL LANGUAGE & GRAMMAR RULE (MANDATORY):\n"
            "- Understand student prompts in any language (Hindi, Gujarati, Marathi, Tamil, Telugu, Bengali, Hinglish, Gujlish, English, or others).\n"
            f"- The student explicitly requested or wrote their prompt in **{requested}**. Write the ENTIRE response (headings, explanations, definitions, keywords, and answers) in accurate, natural, grammatically correct **{requested}** using proper native script, spelling, punctuation, and clean Markdown formatting while preserving technical/code identifiers accurately."
        )
    if lang_hint:
        target_desc = _resolve_target_language_label(lang_hint)
        return (
            "MANDATORY OUTPUT LANGUAGE RULE (STRICT — DO NOT TRANSLATE TO ENGLISH):\n"
            f"- The uploaded study notes are written in **{lang_hint}**.\n"
            f"- Respond in THAT EXACT SAME LANGUAGE (**{target_desc}**) for the entire output, even if the student's instruction prompt is written in English (for example \"short summary\", \"exam points\", \"bullet points\").\n"
            "- Write ALL section headings, overview paragraphs, definitions, key concepts, keywords, bullets, and exam points in that exact native language & script.\n"
            "- Use strictly accurate native grammar, spelling, natural phrasing, proper punctuation, and clean Markdown formatting (never broken transliteration).\n"
            "- Do NOT translate the notes into English unless the student explicitly asks to translate into English."
        )
    return (
        "LANGUAGE RULE (with strict grammar & formatting):\n"
        "- Understand student prompts in any language (Hindi, Gujarati, Marathi, Tamil, Telugu, Bengali, Hinglish, Gujlish, English, or others).\n"
        "- Detect the primary language of the STUDY NOTES CONTENT.\n"
        "- Respond in THAT EXACT SAME LANGUAGE for the entire output (including headings, section titles, definitions, key concepts, keywords, and exam points), unless the student's prompt explicitly asks for a different output language.\n"
        "- Use strictly accurate native grammar, spelling, natural phrasing, proper punctuation, and well-structured Markdown headings/bullets (never broken transliteration).\n"
        "- Do NOT translate non-English study notes into English by default."
    )


def build_summary_prompt(
    document_name: str,
    notes_content: str,
    summary_type: str,
    difficulty: str,
    include_definitions: bool = True,
    include_key_concepts: bool = True,
    include_keywords: bool = True,
    include_exam_points: bool = True,
    include_chapter_wise: bool = False,
    user_prompt: str = "",
) -> str:
    """Construct the grounded summary prompt for Gemini."""
    diff_guide = DIFFICULTY_GUIDANCE.get(difficulty, DIFFICULTY_GUIDANCE["Intermediate"])
    type_guide = SUMMARY_TYPE_GUIDANCE.get(summary_type, SUMMARY_TYPE_GUIDANCE["Medium Summary"])
    custom_focus = (user_prompt or "").strip()
    focus_block = f"\nUSER PROMPT / FOCUS REQUEST:\n{custom_focus}\n" if custom_focus else ""

    extra_sections: list[str] = []
    if include_definitions:
        extra_sections.append("- **Important Definitions**: Key terms and their exact meanings from the notes.")
    if include_key_concepts:
        extra_sections.append("- **Key Concepts**: Core ideas and how they connect.")
    if include_keywords:
        extra_sections.append("- **Important Keywords**: Essential terminology list for quick review.")
    if include_exam_points:
        extra_sections.append("- **Important Exam Points**: High-priority takeaways and likely test areas.")
    if include_chapter_wise:
        extra_sections.append(
            "- **Chapter-wise / Section-wise Explanation**: Break down the material sequentially by headings or logical sections found in the notes."
        )

    extras_block = "\n".join(extra_sections) if extra_sections else "- Include only the main summary."
    lang_rule = build_multilingual_prompt_rule(user_prompt, notes_content)
    requested_lang = infer_requested_output_language(user_prompt)
    detected_lang = detect_document_language_hint(notes_content)
    section_lang_note = (
        requested_lang
        or _resolve_target_language_label(detected_lang)
        or "the exact language of the uploaded notes"
    )
    closing_rule = (
        f"FINAL LANGUAGE CHECK: Write the ENTIRE summary — every heading, bullet, definition, concept, keyword, and exam point — strictly in {section_lang_note} with accurate native script, grammar, and clean Markdown formatting."
    )
    if not requested_lang and detected_lang:
        closing_rule += " Do NOT write English headings or translate these non-English notes into English."

    return f"""You are SDA: Study & Discovery AI, an expert AI EdTech Tutor.

STRICT GROUNDING RULE:
- Base your summary ONLY on the provided study notes below from "{document_name}".
- NEVER invent facts, statistics, or external textbook details that are not supported by the notes.
- If a section or topic is sparse in the notes, summarize only what is present.

{lang_rule}

LEARNING LEVEL ({difficulty}):
{diff_guide}
{focus_block}
SUMMARY FORMAT ({summary_type}):
{type_guide}

REQUIRED SECTIONS (translate ALL section titles and content into {section_lang_note}):
- **Summary Overview** (formatted according to {summary_type})
{extras_block}

STUDY NOTES CONTENT:
\"\"\"
{notes_content}
\"\"\"

{closing_rule}"""


def build_quiz_prompt(
    document_name: str,
    notes_content: str,
    quiz_difficulty: str,
    global_difficulty: str,
    num_questions: int,
    user_prompt: str = "",
) -> str:
    """Construct the structured JSON MCQ generation prompt for Gemini."""
    diff_guide = DIFFICULTY_GUIDANCE.get(global_difficulty, DIFFICULTY_GUIDANCE["Intermediate"])
    custom_focus = (user_prompt or "").strip()
    focus_line = f"\n6. Adapt to the student's prompt request: {custom_focus}" if custom_focus else ""
    lang_rule = build_multilingual_prompt_rule(user_prompt, notes_content)
    return f"""You are an expert educational assessment designer for SDA: Study & Discovery AI.

TASK:
Generate exactly {num_questions} unique Multiple Choice Questions (MCQs) strictly from the study notes below ("{document_name}").

{lang_rule}

RULES:
1. Every question MUST be grounded strictly in the provided notes. Do NOT invent outside facts.
2. Question difficulty target: {quiz_difficulty} (student learning level: {global_difficulty} — {diff_guide}).
3. Each question must have:
   - Exactly 4 distinct options labeled "A", "B", "C", and "D".
   - Exactly 1 unambiguously correct answer ("A", "B", "C", or "D").
   - A clear, concise explanation referencing why the correct answer is right based on the notes.
   - No duplicate or near-duplicate questions.
4. Keep JSON keys strictly in English (`question`, `options`, `A`-`D`, `correct_answer`, `explanation`, `difficulty`).
5. Return ONLY valid JSON — no markdown fences, no commentary before or after.{focus_line}

JSON SCHEMA (return a JSON array of exactly {num_questions} objects):
[
  {{
    "question": "Question text",
    "options": {{
      "A": "Option A",
      "B": "Option B",
      "C": "Option C",
      "D": "Option D"
    }},
    "correct_answer": "A",
    "explanation": "Explanation of the correct answer",
    "difficulty": "{quiz_difficulty}"
  }}
]

STUDY NOTES CONTENT:
\"\"\"
{notes_content}
\"\"\""""


def build_rag_tutor_prompt(
    question: str,
    retrieved_chunks: list[dict],
    chat_history: list[dict],
    difficulty: str,
    include_examples: bool = True,
    allow_general_context: bool = True,
) -> str:
    """Construct the RAG AI Tutor prompt with strict source attribution."""
    diff_guide = DIFFICULTY_GUIDANCE.get(difficulty, DIFFICULTY_GUIDANCE["Intermediate"])

    if retrieved_chunks:
        context_blocks: list[str] = []
        for idx, chunk in enumerate(retrieved_chunks, start=1):
            meta = chunk.get("metadata", {})
            fname = meta.get("filename", "Unknown Note")
            page = meta.get("page_number", "N/A")
            score = chunk.get("similarity", 0.0)
            context_blocks.append(
                f"[Source {idx} | File: {fname} | Page: {page} | Relevance: {score:.2f}]\n"
                f"{chunk.get('text', '')}"
            )
        context_text = "\n\n---\n\n".join(context_blocks)
    else:
        context_text = "NO RELEVANT EXCERPTS WERE RETRIEVED FROM THE UPLOADED NOTES."

    recent_history_lines: list[str] = []
    for turn in chat_history[-6:]:
        recent_history_lines.append(f"Student: {turn.get('user_message', '')}")
        recent_history_lines.append(f"Tutor: {turn.get('ai_response', '')}")
    history_text = "\n".join(recent_history_lines) if recent_history_lines else "None (new conversation)."

    example_rule = (
        "Provide a simple, concrete example when it helps clarify a tough concept."
        if include_examples
        else "Keep the explanation concise without extra examples unless explicitly requested."
    )

    general_rule = (
        "If helpful, you may add a clearly separated section titled '💡 Additional General Explanation' "
        "for intuition or analogies, but NEVER mix general background with what your notes actually say."
        if allow_general_context
        else "Do NOT include any external general explanation beyond what is written in the uploaded notes."
    )

    tutor_lang_rule = build_multilingual_prompt_rule(question, context_text)
    return f"""You are SDA: Study & Discovery AI, a warm, patient, and accurate AI EdTech Tutor.

STUDENT DIFFICULTY LEVEL: {difficulty}
{diff_guide}

{tutor_lang_rule}

CRITICAL INSTRUCTIONS:
1. Understand student questions in any language (Hindi, Gujarati, Hinglish, Gujlish, English, or others) and respond naturally in the student's language or the notes' language.
2. Answer PRIMARILY from the RETRIEVED STUDY NOTES below. Do NOT fabricate or assume textbook details not present in the notes.
3. If the retrieved notes do NOT contain enough information to answer the question, state clearly (in the response language) that the uploaded notes do not contain sufficient information to answer directly.
4. Clearly separate what comes from the student's uploaded notes from any general explanation:
   - Start with **From Your Notes** (and cite the source filename and page number inline, e.g., `[filename, p. 2]`).
   - {general_rule}
5. {example_rule}
6. Respect conversation continuity for follow-up questions.

RECENT CONVERSATION:
{history_text}

RETRIEVED STUDY NOTES:
{context_text}

STUDENT QUESTION:
{question}

Respond clearly in Markdown."""
