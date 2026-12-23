"""Persistent ChromaDB vector store service for Study Buddy."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import Any

from config import CHROMA_COLLECTION_NAME, CHROMA_DIR


class ChromaServiceError(Exception):
    """Raised when ChromaDB vector operations fail."""


class ChromaService:
    """Manages persistent vector storage and semantic retrieval in ChromaDB."""

    def __init__(
        self,
        persist_directory: Path | str = CHROMA_DIR,
        collection_name: str = CHROMA_COLLECTION_NAME,
    ) -> None:
        self.persist_directory = Path(persist_directory)
        self.persist_directory.mkdir(parents=True, exist_ok=True)
        self.collection_name = collection_name
        self._client = None
        self._collection = None
        self._cached_count: int | None = None
        self._chunks_cache: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()

    def warmup(self) -> None:
        """Initialize ChromaDB collection and warm chunk count cache."""
        col = self._get_collection()
        self._cached_count = int(col.count())

    def _get_collection(self):
        """Lazily initialize persistent ChromaDB client and collection."""
        if self._collection is not None:
            return self._collection
        try:
            import chromadb

            self._client = chromadb.PersistentClient(path=str(self.persist_directory))
            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            return self._collection
        except Exception as exc:
            raise ChromaServiceError(
                f"Failed to initialize ChromaDB at '{self.persist_directory}': {exc}"
            ) from exc

    def add_document_chunks(
        self,
        document_id: str,
        chunks: list[dict[str, Any]],
        embeddings: list[list[float]],
    ) -> int:
        """Store document chunks and embeddings in ChromaDB."""
        if not chunks:
            return 0
        if len(chunks) != len(embeddings):
            raise ChromaServiceError(
                "Mismatch between number of chunks and number of embeddings."
            )

        ids: list[str] = []
        documents: list[str] = []
        metadatas: list[dict[str, Any]] = []

        for idx, chunk in enumerate(chunks):
            ids.append(f"{document_id}_chunk_{idx}")
            documents.append(chunk["text"])
            metadatas.append(
                {
                    "document_id": document_id,
                    "filename": str(chunk.get("filename", "Unknown")),
                    "page_number": int(chunk.get("page_number", 1)),
                    "chunk_index": int(chunk.get("chunk_index", idx)),
                }
            )

        try:
            collection = self._get_collection()
            batch_size = 500
            for start in range(0, len(ids), batch_size):
                end = start + batch_size
                collection.upsert(
                    ids=ids[start:end],
                    documents=documents[start:end],
                    embeddings=embeddings[start:end],
                    metadatas=metadatas[start:end],
                )
            self._cached_count = None
            self._chunks_cache.pop(document_id, None)
            return len(ids)
        except ChromaServiceError:
            raise
        except Exception as exc:
            raise ChromaServiceError(
                f"Failed to add chunks for document '{document_id}': {exc}"
            ) from exc

    def query_similar(
        self,
        query_embedding: list[float],
        n_results: int = 5,
        document_id: str | None = None,
        total_chunks: int | None = None,
    ) -> list[dict[str, Any]]:
        """Query ChromaDB for the most semantically relevant chunks."""
        try:
            collection = self._get_collection()
            total = self.count_chunks() if total_chunks is None else total_chunks
            if total == 0:
                return []

            kwargs: dict[str, Any] = {
                "query_embeddings": [query_embedding],
                "n_results": min(n_results, total),
                "include": ["documents", "metadatas", "distances"],
            }
            if document_id:
                kwargs["where"] = {"document_id": document_id}

            raw = collection.query(**kwargs)
            docs = (raw.get("documents") or [[]])[0]
            metas = (raw.get("metadatas") or [[]])[0]
            dists = (raw.get("distances") or [[]])[0]

            results: list[dict[str, Any]] = []
            for text, meta, dist in zip(docs, metas, dists):
                similarity = max(0.0, 1.0 - float(dist)) if dist is not None else 0.0
                results.append(
                    {
                        "text": text,
                        "metadata": meta or {},
                        "distance": float(dist) if dist is not None else 1.0,
                        "similarity": similarity,
                    }
                )
            return results
        except ChromaServiceError:
            raise
        except Exception as exc:
            raise ChromaServiceError(f"ChromaDB similarity search failed: {exc}") from exc

    def get_document_chunks(self, document_id: str) -> list[dict[str, Any]]:
        """Retrieve all stored chunks for a document ordered by chunk_index."""
        cached = self._chunks_cache.get(document_id)
        if cached is not None:
            self._chunks_cache.move_to_end(document_id)
            return cached
        try:
            collection = self._get_collection()
            raw = collection.get(
                where={"document_id": document_id},
                include=["documents", "metadatas"],
            )
            docs = raw.get("documents") or []
            metas = raw.get("metadatas") or []

            items: list[dict[str, Any]] = []
            for text, meta in zip(docs, metas):
                items.append({"text": text, "metadata": meta or {}})
            items.sort(key=lambda x: int(x["metadata"].get("chunk_index", 0)))
            self._chunks_cache[document_id] = items
            if len(self._chunks_cache) > 16:
                self._chunks_cache.popitem(last=False)
            return items
        except ChromaServiceError:
            raise
        except Exception as exc:
            raise ChromaServiceError(
                f"Failed to retrieve chunks for document '{document_id}': {exc}"
            ) from exc

    def delete_document_chunks(self, document_id: str) -> None:
        """Delete all vector chunks belonging to a document."""
        try:
            collection = self._get_collection()
            collection.delete(where={"document_id": document_id})
            self._cached_count = None
            self._chunks_cache.pop(document_id, None)
        except ChromaServiceError:
            raise
        except Exception as exc:
            raise ChromaServiceError(
                f"Failed to delete chunks for document '{document_id}': {exc}"
            ) from exc

    def count_chunks(self) -> int:
        """Return total number of chunks stored in ChromaDB."""
        if self._cached_count is not None:
            return self._cached_count
        try:
            self._cached_count = int(self._get_collection().count())
            return self._cached_count
        except Exception as exc:
            raise ChromaServiceError(f"Failed to count ChromaDB chunks: {exc}") from exc
