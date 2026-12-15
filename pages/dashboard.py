"""Dashboard page for Study Buddy."""

from __future__ import annotations

from typing import Any

import streamlit as st

from utils.helpers import format_file_size


def _navigate_to(page_name: str) -> None:
    st.session_state["current_page"] = page_name
    st.rerun()


def render(ctx: dict[str, Any]) -> None:
    """Render the Student Dashboard."""
    analytics_service = ctx["analytics_service"]
    gemini_service = ctx["gemini_service"]
    difficulty = st.session_state.get("global_difficulty", "Intermediate")

    st.markdown(
        f"""
        <div class="sb-header-card">
            <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.75rem;">
                <div>
                    <h2>Welcome back to Study Buddy</h2>
                    <p>Upload your notes, generate smart summaries, test yourself with AI quizzes, and master difficult concepts.</p>
                </div>
                <span class="sb-badge" style="background:rgba(255,255,255,0.2); color:#FFFFFF; border-color:rgba(255,255,255,0.35);">
                    Level: {difficulty}
                </span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not gemini_service.is_configured():
        st.warning(
            "Gemini API key is not configured yet. Add `GEMINI_API_KEY` to your `.env` file "
            "to enable AI Summaries, Quiz Generation, and the AI Tutor."
        )

    summary = analytics_service.get_dashboard_summary()

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.markdown(
            f"""
            <div class="sb-metric-card">
                <div class="sb-metric-label">Uploaded Notes</div>
                <div class="sb-metric-value">{summary['total_documents']}</div>
                <div class="sb-metric-sub">Indexed in ChromaDB</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col2:
        st.markdown(
            f"""
            <div class="sb-metric-card">
                <div class="sb-metric-label">Quizzes Attempted</div>
                <div class="sb-metric-value">{summary['total_quizzes']}</div>
                <div class="sb-metric-sub">Saved in SQLite</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col3:
        st.markdown(
            f"""
            <div class="sb-metric-card">
                <div class="sb-metric-label">Average Quiz Score</div>
                <div class="sb-metric-value">{summary['average_score']}%</div>
                <div class="sb-metric-sub">Accuracy: {summary['overall_accuracy']}%</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col4:
        st.markdown(
            f"""
            <div class="sb-metric-card">
                <div class="sb-metric-label">Learning Progress</div>
                <div class="sb-metric-value">{summary['learning_progress']}%</div>
                <div class="sb-metric-sub">Best Score: {summary['highest_score']}%</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height:0.6rem'></div>", unsafe_allow_html=True)
    st.progress(min(1.0, float(summary["learning_progress"]) / 100.0))

    st.subheader("Quick Actions")
    qa1, qa2, qa3, qa4 = st.columns(4)
    with qa1:
        if st.button("Upload Notes", use_container_width=True, type="primary"):
            _navigate_to("Upload Notes")
    with qa2:
        if st.button("Generate Summary", use_container_width=True):
            _navigate_to("AI Summary")
    with qa3:
        if st.button("Take a Quiz", use_container_width=True):
            _navigate_to("Generate Quiz")
    with qa4:
        if st.button("Ask AI Tutor", use_container_width=True):
            _navigate_to("Ask AI Tutor")

    st.divider()
    left, right = st.columns(2)

    with left:
        st.subheader("Recent Uploaded Notes")
        recent_docs = summary["recent_documents"]
        if not recent_docs:
            st.info("No study notes uploaded yet. Click **Upload Notes** to get started.")
        else:
            for doc in recent_docs:
                st.markdown(
                    f"""
                    <div class="sb-card">
                        <div style="display:flex; justify-content:space-between; align-items:center;">
                            <strong>{doc['filename']}</strong>
                            <span class="sb-badge">{doc['file_type']}</span>
                        </div>
                        <div style="font-size:0.84rem; opacity:0.8; margin-top:0.35rem;">
                            {format_file_size(doc['file_size'])} · {doc['page_count']} page(s) · {doc['chunk_count']} chunk(s) · {doc['upload_date']} UTC
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    with right:
        st.subheader("Recent Quiz Activity")
        recent_quizzes = summary["recent_quizzes"]
        if not recent_quizzes:
            st.info("No quizzes completed yet. Upload notes and take a quiz to track your scores.")
        else:
            for q in recent_quizzes:
                badge_cls = "sb-badge sb-badge-success" if q["score_percentage"] >= 60 else "sb-badge"
                st.markdown(
                    f"""
                    <div class="sb-card">
                        <div style="display:flex; justify-content:space-between; align-items:center;">
                            <strong>{q['quiz_name']}</strong>
                            <span class="{badge_cls}">{q['score_percentage']}%</span>
                        </div>
                        <div style="font-size:0.84rem; opacity:0.8; margin-top:0.35rem;">
                            Difficulty: {q['difficulty']} · {q['correct_answers']}/{q['total_questions']} correct · {q['completed_at']} UTC
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
