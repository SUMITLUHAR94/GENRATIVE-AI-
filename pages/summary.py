"""AI Summary Generator page."""

from __future__ import annotations

from typing import Any

import streamlit as st

from config import SUMMARY_TYPES


def render(ctx: dict[str, Any]) -> None:
    """Render the AI Summary Generator page."""
    document_service = ctx["document_service"]
    summary_service = ctx["summary_service"]
    difficulty = st.session_state.get("global_difficulty", "Intermediate")

    st.markdown(
        f"""
        <div class="sb-header-card">
            <h2>AI Summary Generator</h2>
            <p>Generate structured, exam-ready summaries grounded strictly in your uploaded notes (Level: <strong>{difficulty}</strong>).</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    docs = document_service.list_documents()
    if not docs:
        st.info("Please upload at least one study note on the **Upload Notes** page first.")
        return

    doc_map = {f"{d['filename']} ({d['page_count']}p)": d["id"] for d in docs}

    col1, col2 = st.columns(2)
    with col1:
        selected_label = st.selectbox("Select Study Document", list(doc_map.keys()))
    with col2:
        summary_type = st.selectbox("Summary Style", SUMMARY_TYPES, index=1)

    st.markdown("##### Additional Study Sections")
    opt1, opt2, opt3, opt4, opt5 = st.columns(5)
    with opt1:
        inc_defs = st.checkbox("Definitions", value=True)
    with opt2:
        inc_concepts = st.checkbox("Key Concepts", value=True)
    with opt3:
        inc_keywords = st.checkbox("Keywords", value=True)
    with opt4:
        inc_exam = st.checkbox("Exam Points", value=True)
    with opt5:
        inc_chapters = st.checkbox("Chapter-wise", value=False)

    doc_id = doc_map[selected_label]

    if st.button("Generate AI Summary", type="primary", use_container_width=True):
        with st.spinner("Analyzing your notes and crafting summary with Gemini..."):
            try:
                result_md = summary_service.generate_summary(
                    document_id=doc_id,
                    summary_type=summary_type,
                    difficulty=difficulty,
                    include_definitions=inc_defs,
                    include_key_concepts=inc_concepts,
                    include_keywords=inc_keywords,
                    include_exam_points=inc_exam,
                    include_chapter_wise=inc_chapters,
                )
                st.session_state["last_summary"] = {
                    "doc_label": selected_label,
                    "summary_type": summary_type,
                    "difficulty": difficulty,
                    "content": result_md,
                }
            except Exception as exc:
                st.error(f"Could not generate summary: {exc}")

    saved = st.session_state.get("last_summary")
    if saved:
        st.divider()
        st.markdown(
            f"**{saved['summary_type']}** · `{saved['doc_label']}` · Level: `{saved['difficulty']}`"
        )
        st.markdown(saved["content"])
        st.download_button(
            label="Download Summary (.md)",
            data=saved["content"],
            file_name="study_buddy_summary.md",
            mime="text/markdown",
        )
