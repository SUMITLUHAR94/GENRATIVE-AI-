"""General helper utilities for text processing, hashing, and formatting."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from config import CHUNK_OVERLAP, CHUNK_SIZE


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
    # Remove null bytes and control chars except newlines and tabs
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    # Normalize line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Collapse excessive spaces/tabs on lines
    text = re.sub(r"[ \t]+", " ", text)
    # Collapse 3+ consecutive newlines to 2
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """Split text into overlapping chunks preferring sentence or word boundaries."""
    cleaned = clean_text(text)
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
            # Prefer breaking at paragraph, sentence, or space near the end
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
        next_start = max(start + 1, end - chunk_overlap)
        start = next_start

    return chunks
