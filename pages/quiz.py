"""Automatic MCQ Quiz Generator & Interactive Quiz Interface."""

from __future__ import annotations

from typing import Any

import streamlit as st

from config import (
    GLOBAL_TO_QUIZ_DIFFICULTY,
    QUIZ_DIFFICULTIES,
    QUIZ_QUESTION_COUNTS,
)


def _start_quiz_session(quiz_payload: dict[str, Any]) -> None:
    """Initialize session state for an active quiz attempt."""
    st.session_state["active_quiz"] = quiz_payload
    st.session_state["quiz_current_idx"] = 0
    st.session_state["quiz_user_answers"] = {}
    st.session_state["quiz_submitted_result"] = None


def render(ctx: dict[str, Any]) -> None:
    """Render the MCQ Quiz Generator and interactive quiz player."""
    document_service = ctx["document_service"]
    quiz_service = ctx["quiz_service"]
    global_diff = st.session_state.get("global_difficulty", "Intermediate")
    default_quiz_diff = GLOBAL_TO_QUIZ_DIFFICULTY.get(global_diff, "Medium")

    st.markdown(
        f"""
        <div class="sb-header-card">
            <h2>Automatic MCQ Quiz Generator</h2>
            <p>Generate note-grounded multiple choice quizzes with instant grading, explanations, and smart retakes (Level: <strong>{global_diff}</strong>).</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    docs = document_service.list_documents()
    if not docs:
        st.info("Upload study materials on the **Upload Notes** page before generating a quiz.")
        return

    doc_map = {f"{d['filename']} ({d['chunk_count']} chunks)": d["id"] for d in docs}

    with st.expander("Create New Quiz", expanded=st.session_state.get("active_quiz") is None):
        c1, c2, c3 = st.columns([2, 1, 1])
        with c1:
            selected_doc = st.selectbox("Source Study Note", list(doc_map.keys()))
        with c2:
            diff_idx = QUIZ_DIFFICULTIES.index(default_quiz_diff)
            quiz_diff = st.selectbox("Quiz Difficulty", QUIZ_DIFFICULTIES, index=diff_idx)
        with c3:
            num_q = st.selectbox("Questions", QUIZ_QUESTION_COUNTS, index=0)

        if st.button("Generate Quiz", type="primary", use_container_width=True):
            with st.spinner("Generating and validating MCQ questions from your notes..."):
                try:
                    quiz_data = quiz_service.generate_quiz(
                        document_id=doc_map[selected_doc],
                        quiz_difficulty=quiz_diff,
                        global_difficulty=global_diff,
                        num_questions=num_q,
                    )
                    _start_quiz_session(quiz_data)
                    st.rerun()
                except Exception as exc:
                    st.error(f"Quiz generation failed: {exc}")

    active_quiz = st.session_state.get("active_quiz")
    if not active_quiz:
        return

    submitted_result = st.session_state.get("quiz_submitted_result")
    questions = active_quiz["questions"]
    total_q = len(questions)

    # ------------------------------------------------------------------
    # Post-submission results view
    # ------------------------------------------------------------------
    if submitted_result is not None:
        st.divider()
        status_text = "PASSED" if submitted_result["passed"] else "NEEDS REVIEW"
        status_color = "#22C55E" if submitted_result["passed"] else "#F59E0B"

        st.markdown(
            f"""
            <div class="sb-card" style="border-left: 5px solid {status_color};">
                <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap;">
                    <h3 style="margin:0;">Quiz Results: {active_quiz['quiz_name']}</h3>
                    <span class="sb-badge" style="color:{status_color}; border-color:{status_color};">{status_text}</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Total Questions", submitted_result["total_questions"])
        m2.metric("Correct Answers", submitted_result["correct_answers"])
        m3.metric("Wrong Answers", submitted_result["wrong_answers"])
        m4.metric("Score", f"{submitted_result['score_percentage']}%")

        # Retake buttons
        wrong_questions = [
            item["raw_question"]
            for item in submitted_result["review"]
            if not item["is_correct"]
        ]
        r1, r2, r3 = st.columns(3)
        with r1:
            if st.button("Retake Full Quiz", use_container_width=True):
                retake = quiz_service.create_retake_quiz(
                    source_quiz=active_quiz,
                    questions_subset=questions,
                    label="Full Retake",
                )
                _start_quiz_session(retake)
                st.rerun()
        with r2:
            if wrong_questions and st.button(
                f"Retry Incorrect ({len(wrong_questions)})",
                type="primary",
                use_container_width=True,
            ):
                retake = quiz_service.create_retake_quiz(
                    source_quiz=active_quiz,
                    questions_subset=wrong_questions,
                    label="Incorrect Retry",
                )
                _start_quiz_session(retake)
                st.rerun()
        with r3:
            if st.button("Clear Current Quiz", use_container_width=True):
                st.session_state["active_quiz"] = None
                st.session_state["quiz_submitted_result"] = None
                st.rerun()

        st.subheader("Detailed Answer Review")
        for item in submitted_result["review"]:
            icon = "✅" if item["is_correct"] else "❌"
            with st.expander(
                f"{icon} Q{item['question_index'] + 1}: {item['question']}",
                expanded=not item["is_correct"],
            ):
                for opt_key in ("A", "B", "C", "D"):
                    opt_val = item["options"][opt_key]
                    marker = ""
                    if opt_key == item["correct_answer"]:
                        marker = " ← **Correct Answer**"
                    if opt_key == item["selected_answer"] and not item["is_correct"]:
                        marker += " (Your Choice)"
                    elif opt_key == item["selected_answer"] and item["is_correct"]:
                        marker += " (Your Choice)"
                    st.markdown(f"- **{opt_key}.** {opt_val}{marker}")
                if item["selected_answer"] == "NONE":
                    st.warning("You did not answer this question.")
                st.info(f"**Explanation:** {item['explanation']}")
        return

    # ------------------------------------------------------------------
    # Active Quiz Interface (One question at a time, no answers revealed)
    # ------------------------------------------------------------------
    st.divider()
    idx = int(st.session_state.get("quiz_current_idx", 0))
    idx = max(0, min(idx, total_q - 1))
    st.session_state["quiz_current_idx"] = idx

    user_answers: dict[int, str] = st.session_state.get("quiz_user_answers", {})
    answered_count = len(user_answers)

    st.markdown(f"### {active_quiz['quiz_name']}")
    st.caption(
        f"Question {idx + 1} of {total_q} · Answered: {answered_count}/{total_q} · "
        f"Difficulty: {questions[idx].get('difficulty', active_quiz['difficulty'])}"
    )
    st.progress((idx + 1) / total_q)

    # Question navigation pills
    nav_cols = st.columns(min(total_q, 10))
    for q_i in range(total_q):
        col = nav_cols[q_i % len(nav_cols)]
        is_answered = q_i in user_answers
        label = f"● {q_i + 1}" if q_i == idx else (f"✓ {q_i + 1}" if is_answered else f"{q_i + 1}")
        if col.button(label, key=f"qnav_{active_quiz['quiz_id']}_{q_i}", use_container_width=True):
            st.session_state["quiz_current_idx"] = q_i
            st.rerun()

    current_q = questions[idx]
    st.markdown(
        f"""
        <div class="sb-card">
            <h4 style="margin:0;">Q{idx + 1}. {current_q['question']}</h4>
        </div>
        """,
        unsafe_allow_html=True,
    )

    option_keys = ["A", "B", "C", "D"]
    option_labels = [f"{k}. {current_q['options'][k]}" for k in option_keys]
    saved_choice = user_answers.get(idx)
    default_radio_idx = option_keys.index(saved_choice) if saved_choice in option_keys else None

    chosen_label = st.radio(
        "Select your answer:",
        options=option_labels,
        index=default_radio_idx,
        key=f"radio_{active_quiz['quiz_id']}_{idx}",
    )
    if chosen_label is not None:
        chosen_key = chosen_label.split(".", 1)[0].strip()
        user_answers[idx] = chosen_key
        st.session_state["quiz_user_answers"] = user_answers

    nav_prev, nav_next, nav_submit = st.columns([1, 1, 1.5])
    with nav_prev:
        if st.button("Previous", disabled=(idx == 0), use_container_width=True):
            st.session_state["quiz_current_idx"] = idx - 1
            st.rerun()
    with nav_next:
        if st.button("Next", disabled=(idx == total_q - 1), use_container_width=True):
            st.session_state["quiz_current_idx"] = idx + 1
            st.rerun()
    with nav_submit:
        if st.button("Submit Quiz", type="primary", use_container_width=True):
            result = quiz_service.grade_and_save_quiz(
                quiz_id=active_quiz["quiz_id"],
                questions=questions,
                user_answers=st.session_state["quiz_user_answers"],
            )
            st.session_state["quiz_submitted_result"] = result
            st.rerun()
