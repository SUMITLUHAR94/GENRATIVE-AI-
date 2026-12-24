"""Sentence Transformers embedding service with lightweight pure-Python fallback."""

from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from collections import OrderedDict
from functools import lru_cache
from typing import Iterable

from config import EMBEDDING_MODEL_NAME

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)
_FALLBACK_DIM = 256


class EmbeddingError(Exception):
    """Raised when embedding generation fails."""


def _local_hash_embed(text: str, dim: int = _FALLBACK_DIM) -> list[float]:
    """Compute a deterministic L2-normalized signed hash vector for lightweight RAG."""
    tokens = [t.lower() for t in _TOKEN_RE.findall(text or "") if len(t) > 1]
    if not tokens:
        tokens = [t.lower() for t in _TOKEN_RE.findall(text or "")]
    vec = [0.0] * dim
    if not tokens:
        return vec

    features = list(tokens)
    features.extend(f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1))

    for feat in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [v / norm for v in vec]
    return vec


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
    except (ImportError, ModuleNotFoundError) as exc:
        raise ImportError(
            f"sentence-transformers is not installed: {exc}"
        ) from exc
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
        self._use_fallback = False

    def _get_model(self):
        return _load_sentence_transformer(self.model_name)

    def warmup(self) -> None:
        """Pre-load embedding weights into memory so the first request is fast."""
        try:
            self._get_model()
        except ImportError:
            self._use_fallback = True

    def embed_texts(self, texts: Iterable[str]) -> list[list[float]]:
        """Generate normalized float vector embeddings for a sequence of texts."""
        text_list = [t for t in texts if t and t.strip()]
        if not text_list:
            return []
        if self._use_fallback:
            return [_local_hash_embed(t) for t in text_list]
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
        except (ImportError, ModuleNotFoundError):
            self._use_fallback = True
            return [_local_hash_embed(t) for t in text_list]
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
