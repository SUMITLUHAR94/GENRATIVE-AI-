"""General helper utilities for text processing, hashing, and formatting."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from config import CHUNK_OVERLAP, CHUNK_SIZE

_RE_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_RE_SPACES = re.compile(r"[ \t]+")
_RE_NEWLINES = re.compile(r"\n{3,}")


def compute_file_hash(data: bytes) -> str:
    """Compute SHA-256 hex digest of raw file bytes."""
    return hashlib.sha256(data).hexdigest()


def sanitize_filename(filename: str) -> str:
    """Return a filesystem-safe filename preserving extension."""
    base = Path(filename).name
    cleaned = re.sub(r"[^A-Za-z0-9._\- ]+", "_", base).strip()
    return cleaned or "uploaded_note.txt"


def format_file_size(num_bytes: int) -> str:
    """Format byte size into a readable string (B, KB, MB)."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def clean_text(text: str) -> str:
    """Normalize whitespace and strip non-printable control characters."""
    if not text:
        return ""
    text = _RE_CONTROL.sub(" ", text)
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _RE_SPACES.sub(" ", text)
    if "\n\n\n" in text:
        text = _RE_NEWLINES.sub("\n\n", text)
    return text.strip()


def chunk_cleaned_text(
    cleaned: str,
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """Split already-cleaned text into overlapping boundary-aware chunks."""
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    if chunk_overlap >= chunk_size:
        chunk_overlap = max(0, chunk_size // 4)

    chunks: list[str] = []
    start = 0
    text_len = len(cleaned)

    while start < text_len:
        end = min(start + chunk_size, text_len)
        if end < text_len:
            window_start = start + max(1, chunk_size // 2)
            split_pos = -1
            for sep in ("\n\n", ". ", "? ", "! ", "\n", " "):
                idx = cleaned.rfind(sep, window_start, end)
                if idx != -1:
                    split_pos = idx + len(sep)
                    break
            if split_pos > start:
                end = split_pos

        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)

        if end >= text_len:
            break
        start = max(start + 1, end - chunk_overlap)

    return chunks


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """Split text into overlapping chunks preferring sentence or word boundaries."""
    return chunk_cleaned_text(clean_text(text), chunk_size=chunk_size, chunk_overlap=chunk_overlap)


def compute_auto_chunk_params(
    pages: list[tuple[int, str]],
    filename: str = "",
) -> tuple[int, int]:
    """Automatically choose chunk_size and chunk_overlap from document length and structure."""
    if not pages:
        return CHUNK_SIZE, CHUNK_OVERLAP

    char_counts = [len(text) for _, text in pages if text]
    total_chars = sum(char_counts)
    page_count = max(1, len(char_counts))
    avg_page_chars = total_chars / page_count
    ext = Path(filename).suffix.lower() if filename else ""

    if total_chars <= 3000:
        return 550, 90
    if ext == ".pdf" and page_count >= 5 and avg_page_chars <= 480:
        return 650, 110
    if total_chars > 350000:
        return 2000, 260
    if total_chars > 120000 or page_count > 80:
        return 1600, 220
    if total_chars > 25000 or page_count > 20:
        return 1200, 200
    return CHUNK_SIZE, CHUNK_OVERLAP
