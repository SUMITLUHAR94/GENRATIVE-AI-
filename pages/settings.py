"""Application Settings and Maintenance page."""

from __future__ import annotations

import os
from typing import Any

import streamlit as st

from config import (
    APP_TITLE,
    APP_VERSION,
    CHROMA_DIR,
    DB_PATH,
    DEFAULT_GEMINI_MODEL,
    ENV_PATH,
    GLOBAL_DIFFICULTIES,
)


def _save_env_setting(key: str, value: str) -> None:
    """Safely update or append a key=value line in the local .env file."""
    lines: list[str] = []
    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()

    updated = False
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k, _ = stripped.split("=", 1)
            if k.strip() == key:
                new_lines.append(f"{key}={value}")
                updated = True
                continue
        new_lines.append(line)

    if not updated:
        new_lines.append(f"{key}={value}")

    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def render(ctx: dict[str, Any]) -> None:
    """Render the Settings page."""
    db = ctx["db"]
    document_service = ctx["document_service"]
    chroma_service = ctx["chroma_service"]
    gemini_service = ctx["gemini_service"]

    st.markdown(
        """
        <div class="sb-header-card">
            <h2>Settings & Configuration</h2>
            <p>Manage your Gemini connection, learning difficulty defaults, AI tutor preferences, theme, and local storage.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 1. Gemini API Configuration
    st.subheader("Gemini API Configuration")
    status_msg = "Configured" if gemini_service.is_configured() else "Not Configured"
    st.caption(f"Current API Key Status: **{status_msg}** · Active Model: `{gemini_service.model_name}`")
    if not gemini_service.is_configured():
        st.info("Add `GEMINI_API_KEY` to your local `.env` file to enable Gemini features.")

    with st.form("gemini_settings_form"):
        new_model = st.text_input(
            "Gemini Model Name",
            value=st.session_state.get("gemini_model_override") or gemini_service.model_name or DEFAULT_GEMINI_MODEL,
        )
        persist_to_env = st.checkbox(
            "Save model to local .env file",
            value=False,
            help="Writes GEMINI_MODEL to study-buddy/.env (excluded by .gitignore).",
        )
        save_model = st.form_submit_button("Save Model Settings", type="primary")

    if save_model:
        if new_model.strip():
            st.session_state["gemini_model_override"] = new_model.strip()
            os.environ["GEMINI_MODEL"] = new_model.strip()
            if persist_to_env:
                _save_env_setting("GEMINI_MODEL", new_model.strip())
            st.success(f"Gemini model set to `{new_model.strip()}`.")

    if st.button("Test Gemini Connection"):
        with st.spinner("Testing Gemini API connectivity..."):
            ok, msg = gemini_service.test_connection()
            if ok:
                st.success(msg)
            else:
                st.error(msg)

    st.divider()

    # 2. Learning & UI Preferences
    st.subheader("Learning & Interface Preferences")
    col1, col2 = st.columns(2)
    with col1:
        current_diff = st.session_state.get("global_difficulty", "Intermediate")
        default_diff = st.selectbox(
            "Default Global Difficulty",
            GLOBAL_DIFFICULTIES,
            index=GLOBAL_DIFFICULTIES.index(current_diff),
        )
        current_theme = st.session_state.get("theme", "Light")
        selected_theme = st.selectbox(
            "Color Theme",
            ["Light", "Dark"],
            index=0 if current_theme == "Light" else 1,
        )

    with col2:
        inc_examples = st.checkbox(
            "Include examples in AI Tutor answers",
            value=bool(st.session_state.get("pref_include_examples", True)),
        )
        allow_general = st.checkbox(
            "Allow clearly separated general intuition in AI Tutor",
            value=bool(st.session_state.get("pref_allow_general", True)),
        )
        top_k = st.slider(
            "RAG Context Chunks (Top-K)",
            min_value=2,
            max_value=10,
            value=int(st.session_state.get("pref_top_k", 5)),
        )

    if st.button("Save Preferences", type="primary"):
        st.session_state["global_difficulty"] = default_diff
        st.session_state["theme"] = selected_theme
        st.session_state["pref_include_examples"] = inc_examples
        st.session_state["pref_allow_general"] = allow_general
        st.session_state["pref_top_k"] = top_k

        db.set_setting("default_difficulty", default_diff)
        db.set_setting("theme", selected_theme)
        db.set_setting("pref_include_examples", "1" if inc_examples else "0")
        db.set_setting("pref_allow_general", "1" if allow_general else "0")
        db.set_setting("pref_top_k", str(top_k))
        st.success("Preferences saved.")
        st.rerun()

    st.divider()

    # 3. Data & Chat Maintenance
    st.subheader("Data & Notes Management")
    m1, m2 = st.columns(2)
    with m1:
        if st.button("Clear All AI Tutor Chat History", use_container_width=True):
            deleted = db.clear_chat_history()
            st.session_state["last_retrieved_chunks"] = []
            st.success(f"Cleared {deleted} chat message(s) from SQLite.")

    with m2:
        chunk_count = chroma_service.count_chunks()
        st.metric("Indexed Vector Chunks (ChromaDB)", chunk_count)

    docs = document_service.list_documents()
    if docs:
        st.markdown("##### Uploaded Documents")
        for doc in docs:
            d1, d2 = st.columns([5, 1])
            d1.markdown(f"- **{doc['filename']}** (`{doc['file_type']}`, {doc['chunk_count']} chunks)")
            if d2.button("Remove", key=f"settings_del_{doc['id']}"):
                document_service.delete_document(doc["id"])
                st.rerun()

    st.divider()

    # 4. Application Info
    st.subheader("Application Information")
    st.markdown(
        f"""
        - **Application:** {APP_TITLE} v{APP_VERSION}
        - **Architecture:** Streamlit + Modular Python Services + Google `google-genai` + ChromaDB + Sentence Transformers + SQLite
        - **SQLite Database:** `{DB_PATH}`
        - **ChromaDB Storage:** `{CHROMA_DIR}`
        """
    )
