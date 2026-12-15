"""Performance Analytics & Quiz History Review page."""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st


def render(ctx: dict[str, Any]) -> None:
    """Render the Performance Analytics and Result Review page."""
    analytics_service = ctx["analytics_service"]
    db = ctx["db"]
    theme = st.session_state.get("theme", "Light")
    plotly_template = "plotly_dark" if theme == "Dark" else "plotly_white"

    st.markdown(
        """
        <div class="sb-header-card">
            <h2>My Learning Performance</h2>
            <p>Track quiz scores, subject accuracy, weak topics needing revision, and review past quiz explanations.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    analytics = analytics_service.get_performance_analytics()
    summary = analytics["summary"]
    history = analytics["history"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Average Score", f"{summary['average_score']}%")
    c2.metric("Highest Score", f"{summary['highest_score']}%")
    c3.metric("Quizzes Attempted", summary["total_quizzes"])
    c4.metric("Overall Accuracy", f"{summary['overall_accuracy']}%")

    if not history:
        st.info("No quiz attempts recorded yet. Complete a quiz to unlock performance charts and weak-topic insights.")
        return

    st.divider()
    chart_left, chart_right = st.columns(2)

    with chart_left:
        st.subheader("Quiz Score History")
        hist_df = pd.DataFrame(
            [
                {
                    "Attempt": i + 1,
                    "Quiz": r["quiz_name"],
                    "Score (%)": float(r["score_percentage"]),
                    "Difficulty": r["difficulty"],
                    "Date": r["completed_at"],
                }
                for i, r in enumerate(history)
            ]
        )
        fig_line = px.line(
            hist_df,
            x="Attempt",
            y="Score (%)",
            markers=True,
            hover_data=["Quiz", "Difficulty", "Date"],
            template=plotly_template,
            range_y=[0, 105],
        )
        fig_line.update_traces(line_color="#6366F1", marker_size=9)
        fig_line.update_layout(margin=dict(l=10, r=10, t=20, b=10))
        st.plotly_chart(fig_line, use_container_width=True)

    with chart_right:
        st.subheader("Subject / Document Performance")
        doc_df = pd.DataFrame(analytics["by_document"])
        if not doc_df.empty:
            fig_bar = px.bar(
                doc_df,
                x="document_name",
                y="average_score",
                color="average_score",
                color_continuous_scale=["#EF4444", "#F59E0B", "#22C55E"],
                range_color=[0, 100],
                labels={"document_name": "Document", "average_score": "Avg Score (%)"},
                template=plotly_template,
            )
            fig_bar.update_layout(margin=dict(l=10, r=10, t=20, b=10), showlegend=False)
            st.plotly_chart(fig_bar, use_container_width=True)

    # Weak-topic analysis
    st.subheader("Weak-Topic Analysis & Revision Recommendations")
    weak_topics = analytics["weak_topics"]
    if not weak_topics:
        st.success("Great job! You are scoring 60% or above across all studied documents.")
    else:
        for wt in weak_topics:
            st.warning(
                f"**{wt['topic']}** — Avg Score: **{wt['average_score']}%** across {wt['attempts']} attempt(s). "
                f"{wt['recommendation']}"
            )

    st.divider()
    st.subheader("Quiz Attempt History")
    table_df = pd.DataFrame(
        [
            {
                "Quiz Name": r["quiz_name"],
                "Document": r["document_name"],
                "Difficulty": r["difficulty"],
                "Correct": f"{r['correct_answers']}/{r['total_questions']}",
                "Score (%)": r["score_percentage"],
                "Completed (UTC)": r["completed_at"],
            }
            for r in reversed(history)
        ]
    )
    st.dataframe(table_df, use_container_width=True, hide_index=True)

    st.subheader("Detailed Result Review")
    recent_first = list(reversed(history))
    review_map = {
        f"{r['quiz_name']} — {r['score_percentage']}% ({r['completed_at']})": r["result_id"]
        for r in recent_first
    }
    selected_review = st.selectbox("Select an attempt to inspect", list(review_map.keys()))
    details = db.get_quiz_result_details(review_map[selected_review])

    if details:
        answers_by_idx = {a["question_id"]: a for a in details["answers"]}
        for idx, q in enumerate(details["questions"]):
            ans = answers_by_idx.get(idx, {})
            is_ok = bool(ans.get("is_correct", 0))
            icon = "✅" if is_ok else "❌"
            selected_opt = ans.get("selected_answer", "NONE")
            correct_opt = q["correct_answer"]

            with st.expander(f"{icon} Q{idx + 1}: {q['question']}", expanded=not is_ok):
                for key in ("A", "B", "C", "D"):
                    marker = ""
                    if key == correct_opt:
                        marker = " ← **Correct**"
                    if key == selected_opt:
                        marker += " (Selected)"
                    st.markdown(f"- **{key}.** {q['options'][key]}{marker}")
                st.info(f"**Explanation:** {q['explanation']}")
