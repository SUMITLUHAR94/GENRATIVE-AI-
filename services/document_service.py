"""Document ingestion, text extraction, chunking, and deletion service."""

from __future__ import annotations

import io
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from docx import Document as DocxDocument
from pypdf import PdfReader

from config import UPLOAD_DIR
from database.db import DatabaseManager
from services.chroma_service import ChromaService
from services.embedding_service import EmbeddingService
from utils.helpers import (
    chunk_cleaned_text,
    clean_text,
    compute_auto_chunk_params,
    compute_file_hash,
    sanitize_filename,
)
from utils.validators import ValidationError, validate_uploaded_file


class DocumentProcessingError(Exception):
    """Raised when document extraction or ingestion fails."""


class DuplicateDocumentError(Exception):
    """Raised when an identical document (matching SHA-256 hash) already exists."""


class DocumentService:
    """Handles upload, text extraction, chunking, embedding, and deletion of study notes."""

    def __init__(
        self,
        db: DatabaseManager,
        embedding_service: EmbeddingService,
        chroma_service: ChromaService,
        upload_dir: Path | str = UPLOAD_DIR,
    ) -> None:
        self.db = db
        self.embedding_service = embedding_service
        self.chroma_service = chroma_service
        self.upload_dir = Path(upload_dir)
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self._content_cache: OrderedDict[tuple[str, int], str] = OrderedDict()

    # ------------------------------------------------------------------
    # Extraction helpers
    # ------------------------------------------------------------------
    @staticmethod
    def extract_pdf_pages(file_bytes: bytes) -> list[tuple[int, str]]:
        """Extract cleaned text page-by-page from a PDF byte stream."""
        try:
            reader = PdfReader(io.BytesIO(file_bytes))
            pages: list[tuple[int, str]] = []
            for idx, page in enumerate(reader.pages, start=1):
                raw_text = page.extract_text() or ""
                cleaned = clean_text(raw_text)
                if cleaned:
                    pages.append((idx, cleaned))
            return pages
        except Exception as exc:
            raise DocumentProcessingError(f"Failed to extract text from PDF: {exc}") from exc

    @staticmethod
    def extract_docx_pages(file_bytes: bytes) -> list[tuple[int, str]]:
        """Extract cleaned text from DOCX paragraphs and tables."""
        try:
            doc = DocxDocument(io.BytesIO(file_bytes))
            parts: list[str] = []
            for para in doc.paragraphs:
                txt = para.text.strip()
                if txt:
                    parts.append(txt)
            for table in doc.tables:
                for row in table.rows:
                    row_cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if row_cells:
                        parts.append(" | ".join(row_cells))
            combined = clean_text("\n".join(parts))
            return [(1, combined)] if combined else []
        except Exception as exc:
            raise DocumentProcessingError(f"Failed to extract text from DOCX: {exc}") from exc

    @staticmethod
    def extract_txt_pages(file_bytes: bytes) -> list[tuple[int, str]]:
        """Extract cleaned text from TXT bytes (UTF-8 with latin-1 fallback)."""
        try:
            try:
                decoded = file_bytes.decode("utf-8")
            except UnicodeDecodeError:
                decoded = file_bytes.decode("latin-1")
            cleaned = clean_text(decoded)
            return [(1, cleaned)] if cleaned else []
        except Exception as exc:
            raise DocumentProcessingError(f"Failed to extract text from TXT: {exc}") from exc

    def extract_pages(self, ext: str, file_bytes: bytes) -> list[tuple[int, str]]:
        """Dispatch text extraction based on file extension."""
        ext_lower = ext.lower()
        if ext_lower == ".pdf":
            return self.extract_pdf_pages(file_bytes)
        if ext_lower == ".docx":
            return self.extract_docx_pages(file_bytes)
        if ext_lower == ".txt":
            return self.extract_txt_pages(file_bytes)
        raise ValidationError(f"Unsupported extension '{ext}'.")

    @staticmethod
    def build_chunks_from_pages(
        pages: list[tuple[int, str]],
        filename: str,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
    ) -> list[dict[str, Any]]:
        """Split extracted pages into metadata-enriched chunks using backend auto chunking."""
        auto_size, auto_overlap = compute_auto_chunk_params(pages, filename=filename)
        resolved_size = auto_size if chunk_size is None else chunk_size
        resolved_overlap = auto_overlap if chunk_overlap is None else chunk_overlap

        chunks: list[dict[str, Any]] = []
        chunk_index = 0
        for page_num, page_text in pages:
            cleaned_page = clean_text(page_text)
            for piece in chunk_cleaned_text(cleaned_page, chunk_size=resolved_size, chunk_overlap=resolved_overlap):
                chunks.append(
                    {
                        "text": piece,
                        "filename": filename,
                        "page_number": page_num,
                        "chunk_index": chunk_index,
                    }
                )
                chunk_index += 1
        return chunks

    # ------------------------------------------------------------------
    # End-to-end ingestion & management
    # ------------------------------------------------------------------
    def process_upload(
        self,
        filename: str,
        file_bytes: bytes,
        progress_callback: Callable[[float, str], None] | None = None,
    ) -> dict[str, Any]:
        """Validate, extract, chunk, embed, and persist an uploaded study document."""

        def _notify(pct: float, msg: str) -> None:
            if progress_callback:
                progress_callback(pct, msg)

        _notify(0.1, f"Validating {filename}...")
        ext, file_type = validate_uploaded_file(filename, len(file_bytes))
        safe_name = sanitize_filename(filename)
        file_hash = compute_file_hash(file_bytes)

        existing = self.db.get_document_by_hash(file_hash)
        if existing:
            raise DuplicateDocumentError(
                f"'{existing['filename']}' has already been uploaded (duplicate content detected)."
            )

        _notify(0.3, f"Extracting text from {safe_name}...")
        pages = self.extract_pages(ext, file_bytes)
        if not pages:
            raise DocumentProcessingError(
                f"'{safe_name}' contains no extractable text. If it is a scanned PDF or image-only file, "
                "please convert it with OCR before uploading."
            )

        _notify(0.5, f"Chunking {len(pages)} page(s) of {safe_name}...")
        chunks = self.build_chunks_from_pages(pages, filename=safe_name)
        if not chunks:
            raise DocumentProcessingError(f"Could not create text chunks from '{safe_name}'.")

        doc_id = str(uuid.uuid4())
        stored_path = self.upload_dir / f"{doc_id}_{safe_name}"

        _notify(0.7, f"Generating embeddings for {len(chunks)} chunk(s)...")
        embeddings = self.embedding_service.embed_texts(c["text"] for c in chunks)

        try:
            _notify(0.85, "Storing vectors in ChromaDB...")
            self.chroma_service.add_document_chunks(
                document_id=doc_id,
                chunks=chunks,
                embeddings=embeddings,
            )

            stored_path.write_bytes(file_bytes)

            _notify(0.95, "Saving metadata in SQLite...")
            record = self.db.insert_document(
                doc_id=doc_id,
                filename=safe_name,
                file_hash=file_hash,
                file_size=len(file_bytes),
                file_type=file_type,
                processing_status="completed",
                page_count=len(pages),
                chunk_count=len(chunks),
            )
            _notify(1.0, f"Completed processing {safe_name}.")
            return record
        except Exception as exc:
            # Rollback partial vector or disk artifacts if SQLite insert fails
            try:
                self.chroma_service.delete_document_chunks(doc_id)
            except Exception:
                pass
            if stored_path.exists():
                stored_path.unlink(missing_ok=True)
            raise DocumentProcessingError(f"Failed to save '{safe_name}': {exc}") from exc

    def list_documents(self) -> list[dict[str, Any]]:
        """Return all uploaded documents ordered by upload date descending."""
        return self.db.list_documents()

    def get_document_content(self, document_id: str, max_chars: int = 30000) -> str:
        """Retrieve (and cache) combined note text for a document scoped to the active workspace."""
        from database.db import get_current_workspace_id

        ws_id = get_current_workspace_id()
        cache_key = (ws_id, document_id, max_chars)
        cached = self._content_cache.get(cache_key)
        if cached is not None:
            self._content_cache.move_to_end(cache_key)
            return cached

        chunks = self.chroma_service.get_document_chunks(document_id)
        if not chunks:
            return ""
        parts: list[str] = []
        total_len = 0
        last_page = None
        for chunk in chunks:
            page = chunk.get("metadata", {}).get("page_number", 1)
            prefix = f"\n[Page {page}]\n" if page != last_page else "\n"
            last_page = page
            piece = prefix + chunk["text"]
            if total_len + len(piece) > max_chars:
                remaining = max_chars - total_len
                if remaining > 100:
                    parts.append(piece[:remaining])
                break
            parts.append(piece)
            total_len += len(piece)
        content = "".join(parts).strip()
        self._content_cache[cache_key] = content
        if len(self._content_cache) > 64:
            self._content_cache.popitem(last=False)
        return content

    def delete_document(self, document_id: str) -> bool:
        """Delete a document from ChromaDB, disk uploads, and SQLite within the active workspace."""
        from database.db import get_current_workspace_id

        doc = self.db.get_document_by_id(document_id)
        if not doc:
            return False

        ws_id = get_current_workspace_id()
        self.chroma_service.delete_document_chunks(document_id)
        for key in [k for k in self._content_cache if k[0] == ws_id and k[1] == document_id]:
            self._content_cache.pop(key, None)

        for candidate in self.upload_dir.glob(f"{document_id}_*"):
            candidate.unlink(missing_ok=True)

        return self.db.delete_document(document_id)
