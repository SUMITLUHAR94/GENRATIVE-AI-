"""RAG-powered Conversational AI Doubt-Solving Tutor page."""

from __future__ import annotations

from typing import Any

import streamlit as st


def render(ctx: dict[str, Any]) -> None:
    """Render the Ask AI Tutor RAG chat page."""
    db = ctx["db"]
    document_service = ctx["document_service"]
    rag_service = ctx["rag_service"]

    difficulty = st.session_state.get("global_difficulty", "Intermediate")
    session_id = st.session_state.get("chat_session_id", "default_session")
    include_examples = st.session_state.get("pref_include_examples", True)
    allow_general = st.session_state.get("pref_allow_general", True)
    top_k = int(st.session_state.get("pref_top_k", 5))

    st.markdown(
        f"""
        <div class="sb-header-card">
            <h2>Ask AI Tutor (RAG)</h2>
            <p>Ask doubts directly from your uploaded study notes with page-level source citations (Level: <strong>{difficulty}</strong>).</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    docs = document_service.list_documents()
    if not docs:
        st.info("Upload your study notes on the **Upload Notes** page so the AI Tutor can search them.")
        return

    doc_options: dict[str, str | None] = {"All Uploaded Notes": None}
    for d in docs:
        doc_options[f"{d['filename']} ({d['page_count']}p)"] = d["id"]

    c1, c2 = st.columns([3, 1])
    with c1:
        scope_label = st.selectbox("Search Scope", list(doc_options.keys()))
    with c2:
        st.markdown("<div style='height:1.75rem'></div>", unsafe_allow_html=True)
        if st.button("Clear Chat", use_container_width=True):
            db.clear_chat_history(session_id=session_id)
            st.session_state["last_retrieved_chunks"] = []
            st.rerun()

    selected_doc_id = doc_options[scope_label]
    history = db.get_chat_history(session_id=session_id, limit=50)

    if not history:
        st.info(
            "Ask any question about your uploaded notes below. "
            "I will cite exact source documents and page numbers!"
        )

    for turn in history:
        with st.chat_message("user"):
            st.markdown(turn["user_message"])
        with st.chat_message("assistant"):
            st.markdown(turn["ai_response"])
            sources = turn.get("sources") or []
            if sources:
                chips = "".join(
                    f"<span class='sb-source-chip'>📄 {s['filename']} · p. {s['page_number']} ({int(s.get('similarity', 0) * 100)}%)</span>"
                    for s in sources
                )
                st.markdown(chips, unsafe_allow_html=True)

    user_prompt = st.chat_input("Ask a question from your study notes...")
    if user_prompt:
        with st.chat_message("user"):
            st.markdown(user_prompt)

        with st.chat_message("assistant"):
            with st.spinner("Searching your notes and preparing explanation..."):
                try:
                    result = rag_service.ask_tutor(
                        question=user_prompt,
                        session_id=session_id,
                        difficulty=difficulty,
                        document_id=selected_doc_id,
                        include_examples=include_examples,
                        allow_general_context=allow_general,
                        top_k=top_k,
                    )
                    st.markdown(result["answer"])
                    sources = result.get("sources") or []
                    if sources:
                        chips = "".join(
                            f"<span class='sb-source-chip'>📄 {s['filename']} · p. {s['page_number']} ({int(s.get('similarity', 0) * 100)}%)</span>"
                            for s in sources
                        )
                        st.markdown(chips, unsafe_allow_html=True)
                    st.session_state["last_retrieved_chunks"] = result.get("retrieved_chunks", [])
                except Exception as exc:
                    st.error(f"AI Tutor could not answer right now: {exc}")

    last_chunks = st.session_state.get("last_retrieved_chunks") or []
    if last_chunks:
        with st.expander("View Retrieved Note Excerpts (Last Answer)"):
            for i, chunk in enumerate(last_chunks, start=1):
                meta = chunk.get("metadata", {})
                st.markdown(
                    f"**Excerpt {i}** — `{meta.get('filename', 'Unknown')}` (Page {meta.get('page_number', 1)}, "
                    f"Relevance: {int(chunk.get('similarity', 0) * 100)}%)"
                )
                st.caption(chunk.get("text", ""))
