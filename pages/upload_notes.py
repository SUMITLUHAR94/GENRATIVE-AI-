"""Notes Upload and Document Management page."""

from __future__ import annotations

from typing import Any

import streamlit as st

from config import MAX_UPLOAD_SIZE_MB
from services.document_service import DocumentProcessingError, DuplicateDocumentError
from utils.helpers import format_file_size
from utils.validators import ValidationError


def render(ctx: dict[str, Any]) -> None:
    """Render the Notes Upload page."""
    document_service = ctx["document_service"]

    st.markdown(
        f"""
        <div class="sb-header-card">
            <h2>Upload Study Notes</h2>
            <p>Drag and drop PDF, DOCX, or TXT files (up to {MAX_UPLOAD_SIZE_MB} MB each). Text is extracted, chunked, embedded, and indexed locally.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    uploaded_files = st.file_uploader(
        "Choose study materials",
        type=["pdf", "docx", "txt"],
        accept_multiple_files=True,
        help="Supported formats: PDF, DOCX, TXT. Duplicate files are automatically detected.",
    )

    if uploaded_files:
        st.markdown("#### Selected Files")
        for f in uploaded_files:
            st.markdown(
                f"- **{f.name}** — `{format_file_size(f.size)}`"
            )

        if st.button("Process & Index Notes", type="primary", use_container_width=True):
            overall_bar = st.progress(0.0)
            status_box = st.empty()
            total_files = len(uploaded_files)

            for idx, uploaded in enumerate(uploaded_files):
                file_bytes = uploaded.getvalue()

                def _progress(pct: float, msg: str, base_idx: int = idx) -> None:
                    overall_pct = min(1.0, (base_idx + pct) / total_files)
                    overall_bar.progress(overall_pct)
                    status_box.info(msg)

                try:
                    record = document_service.process_upload(
                        filename=uploaded.name,
                        file_bytes=file_bytes,
                        progress_callback=_progress,
                    )
                    st.success(
                        f"Indexed **{record['filename']}** "
                        f"({record['page_count']} page(s), {record['chunk_count']} chunk(s))."
                    )
                except DuplicateDocumentError as exc:
                    st.warning(str(exc))
                except (ValidationError, DocumentProcessingError) as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"Unexpected error while processing '{uploaded.name}': {exc}")

            overall_bar.progress(1.0)
            status_box.empty()

    st.divider()
    st.subheader("Document Library & History")
    docs = document_service.list_documents()

    if not docs:
        st.info("Your document library is empty. Upload your first study file above.")
        return

    for doc in docs:
        with st.container():
            c1, c2, c3 = st.columns([5, 2, 1.3])
            with c1:
                st.markdown(f"**{doc['filename']}**")
                st.caption(
                    f"Type: {doc['file_type']} | Size: {format_file_size(doc['file_size'])} | "
                    f"Pages: {doc['page_count']} | Chunks: {doc['chunk_count']}"
                )
            with c2:
                st.caption(f"Uploaded: {doc['upload_date']} UTC")
                st.markdown(
                    f"<span class='sb-badge sb-badge-success'>{doc['processing_status'].title()}</span>",
                    unsafe_allow_html=True,
                )
            with c3:
                if st.button("Delete", key=f"del_doc_{doc['id']}", use_container_width=True):
                    if document_service.delete_document(doc["id"]):
                        st.success(f"Deleted '{doc['filename']}'.")
                        st.rerun()
                    else:
                        st.error("Failed to delete document.")
            st.markdown("<hr style='margin:0.5rem 0; opacity:0.2;'>", unsafe_allow_html=True)
