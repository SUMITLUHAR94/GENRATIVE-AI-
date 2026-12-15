"""Prompt templates for Summary, MCQ Quiz, and RAG AI Tutor."""

from __future__ import annotations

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
) -> str:
    """Construct the grounded summary prompt for Gemini."""
    diff_guide = DIFFICULTY_GUIDANCE.get(difficulty, DIFFICULTY_GUIDANCE["Intermediate"])
    type_guide = SUMMARY_TYPE_GUIDANCE.get(summary_type, SUMMARY_TYPE_GUIDANCE["Medium Summary"])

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

    return f"""You are Study Buddy, an expert AI EdTech Tutor.

STRICT GROUNDING RULE:
- Base your summary ONLY on the provided study notes below from "{document_name}".
- NEVER invent facts, statistics, or external textbook details that are not supported by the notes.
- If a section or topic is sparse in the notes, summarize only what is present.

LEARNING LEVEL ({difficulty}):
{diff_guide}

SUMMARY FORMAT ({summary_type}):
{type_guide}

REQUIRED SECTIONS:
- **Summary Overview** (formatted according to {summary_type})
{extras_block}

STUDY NOTES CONTENT:
\"\"\"
{notes_content}
\"\"\"

Generate a clean, well-formatted Markdown response now."""


def build_quiz_prompt(
    document_name: str,
    notes_content: str,
    quiz_difficulty: str,
    global_difficulty: str,
    num_questions: int,
) -> str:
    """Construct the structured JSON MCQ generation prompt for Gemini."""
    diff_guide = DIFFICULTY_GUIDANCE.get(global_difficulty, DIFFICULTY_GUIDANCE["Intermediate"])
    return f"""You are an expert educational assessment designer for Study Buddy.

TASK:
Generate exactly {num_questions} unique Multiple Choice Questions (MCQs) strictly from the study notes below ("{document_name}").

RULES:
1. Every question MUST be grounded strictly in the provided notes. Do NOT invent outside facts.
2. Question difficulty target: {quiz_difficulty} (student learning level: {global_difficulty} — {diff_guide}).
3. Each question must have:
   - Exactly 4 distinct options labeled "A", "B", "C", and "D".
   - Exactly 1 unambiguously correct answer ("A", "B", "C", or "D").
   - A clear, concise explanation referencing why the correct answer is right based on the notes.
   - No duplicate or near-duplicate questions.
4. Return ONLY valid JSON — no markdown fences, no commentary before or after.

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

    return f"""You are Study Buddy, a warm, patient, and accurate AI EdTech Tutor.

STUDENT DIFFICULTY LEVEL: {difficulty}
{diff_guide}

CRITICAL INSTRUCTIONS:
1. Answer PRIMARILY from the RETRIEVED STUDY NOTES below. Do NOT fabricate or assume textbook details not present in the notes.
2. If the retrieved notes do NOT contain enough information to answer the question, explicitly say:
   "Your uploaded notes do not contain sufficient information to answer this directly."
3. Clearly separate what comes from the student's uploaded notes from any general explanation:
   - Start with **From Your Notes** (and cite the source filename and page number inline, e.g., `[filename, p. 2]`).
   - {general_rule}
4. {example_rule}
5. Respect conversation continuity for follow-up questions.

RECENT CONVERSATION:
{history_text}

RETRIEVED STUDY NOTES:
{context_text}

STUDENT QUESTION:
{question}

Respond clearly in Markdown."""
