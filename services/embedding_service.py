"""Sentence Transformers embedding service for Study Buddy."""

from __future__ import annotations

import os
import threading
from collections import OrderedDict
from functools import lru_cache
from typing import Iterable

from config import EMBEDDING_MODEL_NAME


class EmbeddingError(Exception):
    """Raised when embedding generation fails."""


@lru_cache(maxsize=2)
def _load_sentence_transformer(model_name: str):
    """Load and cache the SentenceTransformer model, preferring local HF cache first."""
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    try:
        from sentence_transformers import SentenceTransformer

        try:
            # Skip slow HuggingFace Hub network/retry checks when model is already cached
            return SentenceTransformer(model_name, local_files_only=True)
        except Exception:
            return SentenceTransformer(model_name)
    except Exception as exc:
        raise EmbeddingError(
            f"Failed to load embedding model '{model_name}': {exc}"
        ) from exc


class EmbeddingService:
    """Generates vector embeddings for document chunks and user queries."""

    def __init__(self, model_name: str = EMBEDDING_MODEL_NAME) -> None:
        self.model_name = model_name
        self._encode_lock = threading.Lock()
        self._query_cache: OrderedDict[str, list[float]] = OrderedDict()

    def _get_model(self):
        return _load_sentence_transformer(self.model_name)

    def warmup(self) -> None:
        """Pre-load embedding weights into memory so the first request is fast."""
        self._get_model()

    def embed_texts(self, texts: Iterable[str]) -> list[list[float]]:
        """Generate normalized float vector embeddings for a sequence of texts."""
        text_list = [t for t in texts if t and t.strip()]
        if not text_list:
            return []
        try:
            import torch

            model = self._get_model()
            with self._encode_lock, torch.inference_mode():
                vectors = model.encode(
                    text_list,
                    batch_size=64,
                    normalize_embeddings=True,
                    show_progress_bar=False,
                    convert_to_numpy=True,
                )
            return vectors.tolist()
        except EmbeddingError:
            raise
        except Exception as exc:
            raise EmbeddingError(f"Failed to encode text embeddings: {exc}") from exc

    def embed_query(self, query: str) -> list[float]:
        """Generate (and cache) a single embedding vector for a search query."""
        cleaned = (query or "").strip()
        if not cleaned:
            raise EmbeddingError("Cannot embed an empty query.")
        cached = self._query_cache.get(cleaned)
        if cached is not None:
            self._query_cache.move_to_end(cleaned)
            return cached

        vectors = self.embed_texts([cleaned])
        if not vectors:
            raise EmbeddingError("Embedding model returned no vector for query.")
        result = vectors[0]
        self._query_cache[cleaned] = result
        if len(self._query_cache) > 128:
            self._query_cache.popitem(last=False)
        return result
