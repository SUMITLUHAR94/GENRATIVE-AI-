"""Document ingestion, text extraction, chunking, and deletion service."""

from __future__ import annotations

import base64
import io
import re
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

import httpx
from docx import Document as DocxDocument
from pypdf import PdfReader, PdfWriter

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

_MAX_PDF_PAGES = 350
_MAX_OCR_PDF_PAGES = 40
_OCR_SLICE_PAGES = 8
_MAX_CHUNKS_PER_DOC = 320
_RAW_DISK_LIMIT_BYTES = 10 * 1024 * 1024
_GEMINI_OCR_MODEL = "gemini-2.5-flash"
_GEMINI_OCR_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{_GEMINI_OCR_MODEL}:generateContent"


def _extract_pdf_page_range(file_bytes: bytes, start_idx: int, end_idx: int) -> list[tuple[int, str]]:
    """Worker helper to extract a slice of PDF pages using plain + layout extraction modes."""
    reader = PdfReader(io.BytesIO(file_bytes), strict=False)
    out: list[tuple[int, str]] = []
    for idx in range(start_idx, min(end_idx, len(reader.pages))):
        raw_text = ""
        page = reader.pages[idx]
        try:
            raw_text = page.extract_text() or ""
        except Exception:
            raw_text = ""
        if len(raw_text.strip()) < 5:
            try:
                raw_text = page.extract_text(extraction_mode="layout") or ""
            except Exception:
                pass
        if raw_text:
            cleaned = clean_text(raw_text)
            if cleaned:
                out.append((idx + 1, cleaned))
    return out


def _ocr_pdf_slice_with_gemini(pdf_slice_bytes: bytes, start_page: int, gemini_api_key: str) -> list[tuple[int, str]]:
    """Use Gemini 2.5 Flash multimodal PDF understanding to OCR scanned/non-Latin PDFs verbatim."""
    b64_pdf = base64.b64encode(pdf_slice_bytes).decode("ascii")
    instruction = (
        f"Transcribe ALL readable text from this PDF document (starting at page {start_page}) "
        "in its EXACT ORIGINAL language and script (Gujarati, Hindi, Marathi, Tamil, Telugu, Bengali, "
        "Arabic, Chinese, Japanese, Korean, Spanish, French, English, etc.). "
        "Do NOT translate, summarize, or skip content. Preserve headings, bullet points, formulas, and tables. "
        f"Prefix each page clearly with [PAGE {start_page}], [PAGE {start_page + 1}], etc."
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"inline_data": {"mime_type": "application/pdf", "data": b64_pdf}},
                    {"text": instruction},
                ]
            }
        ],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 8192},
    }
    try:
        resp = httpx.post(
            _GEMINI_OCR_URL,
            headers={"x-goog-api-key": gemini_api_key.strip(), "Content-Type": "application/json"},
            json=payload,
            timeout=60.0,
        )
    except Exception:
        return []
    if resp.status_code >= 400:
        return []
    try:
        data = resp.json()
        parts = data["candidates"][0]["content"]["parts"]
        full_text = "\n".join(str(p.get("text") or "") for p in parts).strip()
    except Exception:
        return []
    if not full_text:
        return []

    # Parse [PAGE N] markers back into numbered pages
    sections = re.split(r"\[PAGE\s+(\d+)\]", full_text, flags=re.IGNORECASE)
    parsed: list[tuple[int, str]] = []
    if len(sections) >= 3:
        for i in range(1, len(sections) - 1, 2):
            try:
                pnum = int(sections[i])
            except ValueError:
                pnum = start_page
            cleaned = clean_text(sections[i + 1])
            if cleaned:
                parsed.append((pnum, cleaned))
    if not parsed:
        cleaned = clean_text(full_text)
        if cleaned:
            parsed.append((start_page, cleaned))
    return parsed


def extract_pdf_pages_with_gemini_ocr(file_bytes: bytes, gemini_api_key: str) -> list[tuple[int, str]]:
    """Split a scanned/regional-language PDF into small PDF slices and OCR them in parallel via Gemini."""
    key = (gemini_api_key or "").strip()
    if not key:
        return []
    try:
        reader = PdfReader(io.BytesIO(file_bytes), strict=False)
        total_pages = min(len(reader.pages), _MAX_OCR_PDF_PAGES)
    except Exception:
        return []
    if total_pages <= 0:
        return []

    slices: list[tuple[int, bytes]] = []
    # Inline PDF payloads work fastest when kept well under 10 MB per call
    if len(file_bytes) <= 9 * 1024 * 1024 and total_pages <= 12:
        slices.append((1, file_bytes))
    else:
        for start_idx in range(0, total_pages, _OCR_SLICE_PAGES):
            writer = PdfWriter()
            end_idx = min(start_idx + _OCR_SLICE_PAGES, total_pages)
            for idx in range(start_idx, end_idx):
                writer.add_page(reader.pages[idx])
            buf = io.BytesIO()
            writer.write(buf)
            slice_bytes = buf.getvalue()
            if len(slice_bytes) <= 14 * 1024 * 1024:
                slices.append((start_idx + 1, slice_bytes))

    if not slices:
        return []

    pages: list[tuple[int, str]] = []
    with ThreadPoolExecutor(max_workers=min(3, len(slices))) as pool:
        futures = [pool.submit(_ocr_pdf_slice_with_gemini, b, p_start, key) for p_start, b in slices]
        for fut in futures:
            try:
                pages.extend(fut.result())
            except Exception:
                pass
    pages.sort(key=lambda item: item[0])
    return pages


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
        """Extract cleaned text page-by-page (parallelized for large multi-page PDFs)."""
        try:
            reader = PdfReader(io.BytesIO(file_bytes), strict=False)
            total_pages = min(len(reader.pages), _MAX_PDF_PAGES)
            if total_pages <= 0:
                return []
            if total_pages <= 16:
                return _extract_pdf_page_range(file_bytes, 0, total_pages)

            workers = min(4, max(2, total_pages // 15))
            chunk_span = (total_pages + workers - 1) // workers
            ranges = [
                (start, min(start + chunk_span, total_pages))
                for start in range(0, total_pages, chunk_span)
            ]
            pages: list[tuple[int, str]] = []
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for batch in pool.map(lambda r: _extract_pdf_page_range(file_bytes, r[0], r[1]), ranges):
                    pages.extend(batch)
            pages.sort(key=lambda item: item[0])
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
        already_cleaned: bool = False,
    ) -> list[dict[str, Any]]:
        """Split extracted pages into metadata-enriched chunks with adaptive fast scaling."""
        auto_size, auto_overlap = compute_auto_chunk_params(pages, filename=filename)
        total_chars = sum(len(t) for _, t in pages if t)
        if chunk_size is None and total_chars > 300_000:
            auto_size = max(auto_size, min(3600, max(2000, total_chars // 260)))
            auto_overlap = max(180, min(320, auto_size // 10))
        resolved_size = auto_size if chunk_size is None else chunk_size
        resolved_overlap = auto_overlap if chunk_overlap is None else chunk_overlap

        chunks: list[dict[str, Any]] = []
        chunk_index = 0
        for page_num, page_text in pages:
            cleaned_page = page_text if already_cleaned else clean_text(page_text)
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
                if chunk_index >= _MAX_CHUNKS_PER_DOC:
                    return chunks
        return chunks

    # ------------------------------------------------------------------
    # End-to-end ingestion & management
    # ------------------------------------------------------------------
    def process_upload(
        self,
        filename: str,
        file_bytes: bytes,
        progress_callback: Callable[[float, str], None] | None = None,
        gemini_api_key: str | None = None,
    ) -> dict[str, Any]:
        """Validate, extract (with Gemini OCR fallback for scanned/non-Latin PDFs), chunk, embed, and persist."""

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
        ocr_used = False
        if not pages and ext.lower() == ".pdf":
            if (gemini_api_key or "").strip():
                _notify(0.4, f"Reading scanned / multilingual PDF pages of {safe_name} with Gemini Vision...")
                pages = extract_pdf_pages_with_gemini_ocr(file_bytes, gemini_api_key or "")
                ocr_used = bool(pages)
            if not pages:
                if (gemini_api_key or "").strip():
                    raise DocumentProcessingError(
                        f"'{safe_name}' appears to be image-only or encrypted and could not be read automatically. "
                        "Try a smaller slice (under 40 pages) or check your Gemini API key quota."
                    )
                raise DocumentProcessingError(
                    f"'{safe_name}' is a scanned or image-based PDF (no embedded text layer). "
                    "Connect a free Gemini API key under Connect AI so SDA can automatically read Gujarati, Hindi, and scanned PDFs."
                )
        if not pages:
            raise DocumentProcessingError(
                f"'{safe_name}' contains no extractable text."
            )

        _notify(0.5, f"Chunking {len(pages)} page(s) of {safe_name}...")
        chunks = self.build_chunks_from_pages(pages, filename=safe_name, already_cleaned=True)
        if not chunks:
            raise DocumentProcessingError(f"Could not create text chunks from '{safe_name}'.")

        # Detect document language/script so AI answers preserve the PDF's language automatically
        sample_text = " ".join(p_txt[:400] for _, p_txt in pages[:4])
        try:
            from utils.prompts import detect_document_language_hint
            detected_language = detect_document_language_hint(sample_text) or ""
        except Exception:
            detected_language = ""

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

            # Skip duplicating huge (>10MB) raw files on disk; indexed chunks live in Chroma/SQLite.
            if len(file_bytes) <= _RAW_DISK_LIMIT_BYTES:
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
            if isinstance(record, dict):
                record["ocr_used"] = ocr_used
                if detected_language:
                    record["detected_language"] = detected_language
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
