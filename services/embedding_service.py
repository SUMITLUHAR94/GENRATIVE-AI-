"""Sentence Transformers embedding service for Study Buddy."""

from __future__ import annotations

from functools import lru_cache
from typing import Iterable

from config import EMBEDDING_MODEL_NAME


class EmbeddingError(Exception):
    """Raised when embedding generation fails."""


@lru_cache(maxsize=2)
def _load_sentence_transformer(model_name: str):
    """Load and cache the SentenceTransformer model."""
    try:
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(model_name)
    except Exception as exc:
        raise EmbeddingError(
            f"Failed to load embedding model '{model_name}': {exc}"
        ) from exc


class EmbeddingService:
    """Generates vector embeddings for document chunks and user queries."""

    def __init__(self, model_name: str = EMBEDDING_MODEL_NAME) -> None:
        self.model_name = model_name

    def _get_model(self):
        return _load_sentence_transformer(self.model_name)

    def embed_texts(self, texts: Iterable[str]) -> list[list[float]]:
        """Generate normalized float vector embeddings for a sequence of texts."""
        text_list = [t for t in texts if t and t.strip()]
        if not text_list:
            return []
        try:
            model = self._get_model()
            vectors = model.encode(
                text_list,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            return [vec.tolist() for vec in vectors]
        except EmbeddingError:
            raise
        except Exception as exc:
            raise EmbeddingError(f"Failed to encode text embeddings: {exc}") from exc

    def embed_query(self, query: str) -> list[float]:
        """Generate a single embedding vector for a search query."""
        cleaned = (query or "").strip()
        if not cleaned:
            raise EmbeddingError("Cannot embed an empty query.")
        vectors = self.embed_texts([cleaned])
        if not vectors:
            raise EmbeddingError("Embedding model returned no vector for query.")
        return vectors[0]
