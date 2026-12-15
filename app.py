"""Study Buddy – AI EdTech Tutor main Streamlit entrypoint."""

from __future__ import annotations

import streamlit as st

from config import APP_SUBTITLE, APP_TITLE, GLOBAL_DIFFICULTIES, NAV_PAGES
from database.db import DatabaseManager
from pages import (
    ai_tutor,
    dashboard,
    performance,
    quiz,
    settings,
    summary,
    upload_notes,
)
from services.analytics_service import AnalyticsService
from services.chroma_service import ChromaService
from services.document_service import DocumentService
from services.embedding_service import EmbeddingService
from services.gemini_service import GeminiService
from services.quiz_service import QuizService
from services.rag_service import RAGService
from services.summary_service import SummaryService
from utils.styles import get_theme_css

st.set_page_config(
    page_title=f"{APP_TITLE} – {APP_SUBTITLE}",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)


@st.cache_resource
def _get_core_resources():
    """Initialize and cache persistent DB, embedding model, and ChromaDB client."""
    db = DatabaseManager()
    embedding_service = EmbeddingService()
    chroma_service = ChromaService()
    document_service = DocumentService(
        db=db,
        embedding_service=embedding_service,
        chroma_service=chroma_service,
    )
    analytics_service = AnalyticsService(db=db)
    return db, embedding_service, chroma_service, document_service, analytics_service


def _init_session_state(db: DatabaseManager) -> None:
    """Load persisted non-secret defaults into Streamlit session state."""
    if "initialized" in st.session_state:
        return

    st.session_state["current_page"] = "Dashboard"
    st.session_state["chat_session_id"] = "default_session"
    st.session_state["global_difficulty"] = db.get_setting("default_difficulty", "Intermediate")
    if st.session_state["global_difficulty"] not in GLOBAL_DIFFICULTIES:
        st.session_state["global_difficulty"] = "Intermediate"

    st.session_state["theme"] = db.get_setting("theme", "Light")
    st.session_state["pref_include_examples"] = db.get_setting("pref_include_examples", "1") == "1"
    st.session_state["pref_allow_general"] = db.get_setting("pref_allow_general", "1") == "1"
    st.session_state["pref_top_k"] = int(db.get_setting("pref_top_k", "5") or "5")
    st.session_state["initialized"] = True


def _build_context() -> dict:
    """Assemble service container with current session overrides for Gemini."""
    db, embedding_service, chroma_service, document_service, analytics_service = _get_core_resources()
    _init_session_state(db)

    gemini_service = GeminiService(
        model_name=st.session_state.get("gemini_model_override"),
    )
    summary_service = SummaryService(
        document_service=document_service,
        gemini_service=gemini_service,
    )
    quiz_service = QuizService(
        db=db,
        document_service=document_service,
        gemini_service=gemini_service,
    )
    rag_service = RAGService(
        db=db,
        embedding_service=embedding_service,
        chroma_service=chroma_service,
        gemini_service=gemini_service,
    )

    return {
        "db": db,
        "embedding_service": embedding_service,
        "chroma_service": chroma_service,
        "document_service": document_service,
        "analytics_service": analytics_service,
        "gemini_service": gemini_service,
        "summary_service": summary_service,
        "quiz_service": quiz_service,
        "rag_service": rag_service,
    }


def _render_sidebar(ctx: dict) -> str:
    """Render sidebar navigation, global difficulty selector, and theme toggle."""
    with st.sidebar:
        st.markdown(
            f"""
            <div style="padding:0.4rem 0 0.8rem 0;">
                <h2 style="margin:0; font-size:1.35rem;">🎓 {APP_TITLE}</h2>
                <p style="margin:0.15rem 0 0 0; font-size:0.82rem; opacity:0.75;">{APP_SUBTITLE}</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        nav_icons = {
            "Dashboard": "🏠 Dashboard",
            "Upload Notes": "📤 Upload Notes",
            "AI Summary": "📝 AI Summary",
            "Generate Quiz": "❓ Generate Quiz",
            "Ask AI Tutor": "💬 Ask AI Tutor",
            "My Performance": "📊 My Performance",
            "Settings": "⚙️ Settings",
        }
        current = st.session_state.get("current_page", "Dashboard")
        current_idx = NAV_PAGES.index(current) if current in NAV_PAGES else 0

        selected_page = st.radio(
            "Navigation",
            options=NAV_PAGES,
            index=current_idx,
            format_func=lambda p: nav_icons.get(p, p),
            label_visibility="collapsed",
        )
        if selected_page != current:
            st.session_state["current_page"] = selected_page

        st.divider()
        st.markdown("**Learning Difficulty**")
        curr_diff = st.session_state.get("global_difficulty", "Intermediate")
        diff = st.select_slider(
            "Difficulty",
            options=GLOBAL_DIFFICULTIES,
            value=curr_diff,
            label_visibility="collapsed",
            help="Influences Summary complexity, Quiz difficulty, and AI Tutor explanation depth.",
        )
        if diff != curr_diff:
            st.session_state["global_difficulty"] = diff

        theme_col1, theme_col2 = st.columns([2, 1])
        with theme_col1:
            st.caption("Appearance")
        with theme_col2:
            is_dark = st.session_state.get("theme", "Light") == "Dark"
            if st.button("🌙" if not is_dark else "☀️", use_container_width=True, help="Toggle Light/Dark theme"):
                new_theme = "Dark" if not is_dark else "Light"
                st.session_state["theme"] = new_theme
                ctx["db"].set_setting("theme", new_theme)
                st.rerun()

        st.divider()
        api_ok = ctx["gemini_service"].is_configured()
        doc_count = len(ctx["document_service"].list_documents())
        st.caption(f"Notes Indexed: **{doc_count}**")
        st.caption(f"Gemini API: **{'Ready' if api_ok else 'Missing Key'}**")

    return st.session_state.get("current_page", "Dashboard")


def main() -> None:
    """Run the Study Buddy Streamlit application."""
    ctx = _build_context()
    st.markdown(get_theme_css(st.session_state.get("theme", "Light")), unsafe_allow_html=True)

    page = _render_sidebar(ctx)

    page_handlers = {
        "Dashboard": dashboard.render,
        "Upload Notes": upload_notes.render,
        "AI Summary": summary.render,
        "Generate Quiz": quiz.render,
        "Ask AI Tutor": ai_tutor.render,
        "My Performance": performance.render,
        "Settings": settings.render,
    }
    handler = page_handlers.get(page, dashboard.render)
    handler(ctx)


if __name__ == "__main__":
    main()
