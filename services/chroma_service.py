"""Persistent ChromaDB vector store service with SQLite fallback and per-device isolation."""

from __future__ import annotations

import json
import math
try:
    import sqlite3
except ImportError:
    from pysqlite3 import dbapi2 as sqlite3
from collections import OrderedDict
from pathlib import Path
from typing import Any

from config import CHROMA_COLLECTION_NAME, CHROMA_DIR
from database.db import get_current_workspace_id


class ChromaServiceError(Exception):
    """Raised when ChromaDB vector operations fail."""


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


class ChromaService:
    """Manages persistent vector storage and semantic retrieval scoped per device workspace."""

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
        self._use_sqlite_fallback = False
        self._fallback_db_path = self.persist_directory / "chunks_fallback.db"
        self._cached_counts: dict[str, int] = {}
        self._chunks_cache: OrderedDict[tuple[str, str], list[dict[str, Any]]] = OrderedDict()

    def _init_fallback_db(self) -> None:
        self.persist_directory.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._fallback_db_path), timeout=30.0)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fallback_chunks (
                    id TEXT PRIMARY KEY,
                    collection_name TEXT NOT NULL,
                    workspace_id TEXT NOT NULL DEFAULT 'default',
                    document_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    page_number INTEGER NOT NULL,
                    filename TEXT NOT NULL,
                    text TEXT NOT NULL,
                    embedding_json TEXT NOT NULL
                )
                """
            )
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(fallback_chunks)").fetchall()}
            if "workspace_id" not in cols:
                conn.execute(
                    "ALTER TABLE fallback_chunks ADD COLUMN workspace_id TEXT NOT NULL DEFAULT 'default'"
                )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_fb_ws_doc ON fallback_chunks(collection_name, workspace_id, document_id)"
            )
            conn.commit()
        finally:
            conn.close()

    def _ensure_backend(self) -> bool:
        """Return True when using ChromaDB, False when using the SQLite fallback."""
        if self._collection is not None:
            return True
        if self._use_sqlite_fallback:
            self._init_fallback_db()
            return False
        try:
            import chromadb

            self._client = chromadb.PersistentClient(path=str(self.persist_directory))
            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            return True
        except (ImportError, ModuleNotFoundError):
            self._use_sqlite_fallback = True
            self._init_fallback_db()
            return False
        except Exception as exc:
            raise ChromaServiceError(
                f"Failed to initialize ChromaDB at '{self.persist_directory}': {exc}"
            ) from exc

    def warmup(self) -> None:
        """Initialize vector store backend and warm chunk count cache."""
        self.count_chunks()

    def _get_collection(self):
        """Lazily initialize persistent ChromaDB client and collection."""
        if not self._ensure_backend():
            raise ChromaServiceError("ChromaDB is not installed; using SQLite fallback store.")
        return self._collection

    def add_document_chunks(
        self,
        document_id: str,
        chunks: list[dict[str, Any]],
        embeddings: list[list[float]],
    ) -> int:
        """Store document chunks and embeddings scoped to the active workspace."""
        if not chunks:
            return 0
        if len(chunks) != len(embeddings):
            raise ChromaServiceError(
                "Mismatch between number of chunks and number of embeddings."
            )

        ws_id = get_current_workspace_id()
        ids: list[str] = []
        documents: list[str] = []
        metadatas: list[dict[str, Any]] = []

        for idx, chunk in enumerate(chunks):
            ids.append(f"{ws_id}_{document_id}_chunk_{idx}")
            documents.append(chunk["text"])
            metadatas.append(
                {
                    "workspace_id": ws_id,
                    "document_id": document_id,
                    "filename": str(chunk.get("filename", "Unknown")),
                    "page_number": int(chunk.get("page_number", 1)),
                    "chunk_index": int(chunk.get("chunk_index", idx)),
                }
            )

        try:
            if self._ensure_backend():
                collection = self._collection
                batch_size = 500
                for start in range(0, len(ids), batch_size):
                    end = start + batch_size
                    collection.upsert(
                        ids=ids[start:end],
                        documents=documents[start:end],
                        embeddings=embeddings[start:end],
                        metadatas=metadatas[start:end],
                    )
            else:
                conn = sqlite3.connect(str(self._fallback_db_path), timeout=30.0)
                try:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO fallback_chunks (
                            id, collection_name, workspace_id, document_id, chunk_index,
                            page_number, filename, text, embedding_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        [
                            (
                                cid,
                                self.collection_name,
                                ws_id,
                                meta["document_id"],
                                meta["chunk_index"],
                                meta["page_number"],
                                meta["filename"],
                                text,
                                json.dumps(vec),
                            )
                            for cid, text, meta, vec in zip(ids, documents, metadatas, embeddings)
                        ],
                    )
                    conn.commit()
                finally:
                    conn.close()

            self._cached_counts.pop(ws_id, None)
            self._chunks_cache.pop((ws_id, document_id), None)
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
        """Query ChromaDB (or SQLite fallback) for the most relevant chunks in the active workspace."""
        ws_id = get_current_workspace_id()
        try:
            if self._ensure_backend():
                collection = self._collection
                total = self.count_chunks() if total_chunks is None else total_chunks
                if total == 0:
                    return []

                where_filter: dict[str, Any] = (
                    {"$and": [{"workspace_id": ws_id}, {"document_id": document_id}]}
                    if document_id
                    else {"workspace_id": ws_id}
                )
                kwargs: dict[str, Any] = {
                    "query_embeddings": [query_embedding],
                    "n_results": min(n_results, total),
                    "where": where_filter,
                    "include": ["documents", "metadatas", "distances"],
                }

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

            # SQLite fallback cosine similarity scan scoped by workspace_id
            conn = sqlite3.connect(str(self._fallback_db_path), timeout=30.0)
            try:
                if document_id:
                    rows = conn.execute(
                        """
                        SELECT document_id, chunk_index, page_number, filename, text, embedding_json
                        FROM fallback_chunks
                        WHERE collection_name = ? AND workspace_id = ? AND document_id = ?
                        """,
                        (self.collection_name, ws_id, document_id),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT document_id, chunk_index, page_number, filename, text, embedding_json
                        FROM fallback_chunks
                        WHERE collection_name = ? AND workspace_id = ?
                        """,
                        (self.collection_name, ws_id),
                    ).fetchall()
            finally:
                conn.close()

            if not rows:
                return []

            scored: list[dict[str, Any]] = []
            for doc_id, chunk_idx, page_num, filename, text, emb_json in rows:
                try:
                    vec = json.loads(emb_json)
                except Exception:
                    vec = []
                sim = _cosine_similarity(query_embedding, vec)
                scored.append(
                    {
                        "text": text,
                        "metadata": {
                            "workspace_id": ws_id,
                            "document_id": doc_id,
                            "filename": filename,
                            "page_number": int(page_num),
                            "chunk_index": int(chunk_idx),
                        },
                        "distance": max(0.0, 1.0 - sim),
                        "similarity": sim,
                    }
                )
            scored.sort(key=lambda item: item["similarity"], reverse=True)
            return scored[: max(1, n_results)]
        except ChromaServiceError:
            raise
        except Exception as exc:
            raise ChromaServiceError(f"ChromaDB similarity search failed: {exc}") from exc

    def get_document_chunks(self, document_id: str) -> list[dict[str, Any]]:
        """Retrieve all stored chunks for a document in the active workspace ordered by chunk_index."""
        ws_id = get_current_workspace_id()
        cache_key = (ws_id, document_id)
        cached = self._chunks_cache.get(cache_key)
        if cached is not None:
            self._chunks_cache.move_to_end(cache_key)
            return cached
        try:
            items: list[dict[str, Any]] = []
            if self._ensure_backend():
                raw = self._collection.get(
                    where={"$and": [{"workspace_id": ws_id}, {"document_id": document_id}]},
                    include=["documents", "metadatas"],
                )
                docs = raw.get("documents") or []
                metas = raw.get("metadatas") or []
                for text, meta in zip(docs, metas):
                    items.append({"text": text, "metadata": meta or {}})
                items.sort(key=lambda x: int(x["metadata"].get("chunk_index", 0)))
            else:
                conn = sqlite3.connect(str(self._fallback_db_path), timeout=30.0)
                try:
                    rows = conn.execute(
                        """
                        SELECT document_id, chunk_index, page_number, filename, text
                        FROM fallback_chunks
                        WHERE collection_name = ? AND workspace_id = ? AND document_id = ?
                        ORDER BY chunk_index ASC
                        """,
                        (self.collection_name, ws_id, document_id),
                    ).fetchall()
                finally:
                    conn.close()
                for doc_id, chunk_idx, page_num, filename, text in rows:
                    items.append(
                        {
                            "text": text,
                            "metadata": {
                                "workspace_id": ws_id,
                                "document_id": doc_id,
                                "filename": filename,
                                "page_number": int(page_num),
                                "chunk_index": int(chunk_idx),
                            },
                        }
                    )

            self._chunks_cache[cache_key] = items
            if len(self._chunks_cache) > 64:
                self._chunks_cache.popitem(last=False)
            return items
        except ChromaServiceError:
            raise
        except Exception as exc:
            raise ChromaServiceError(
                f"Failed to retrieve chunks for document '{document_id}': {exc}"
            ) from exc

    def delete_document_chunks(self, document_id: str) -> None:
        """Delete all vector chunks belonging to a document in the active workspace."""
        ws_id = get_current_workspace_id()
        try:
            if self._ensure_backend():
                self._collection.delete(
                    where={"$and": [{"workspace_id": ws_id}, {"document_id": document_id}]}
                )
            else:
                conn = sqlite3.connect(str(self._fallback_db_path), timeout=30.0)
                try:
                    conn.execute(
                        "DELETE FROM fallback_chunks WHERE collection_name = ? AND workspace_id = ? AND document_id = ?",
                        (self.collection_name, ws_id, document_id),
                    )
                    conn.commit()
                finally:
                    conn.close()
            self._cached_counts.pop(ws_id, None)
            self._chunks_cache.pop((ws_id, document_id), None)
        except ChromaServiceError:
            raise
        except Exception as exc:
            raise ChromaServiceError(
                f"Failed to delete chunks for document '{document_id}': {exc}"
            ) from exc

    def count_chunks(self) -> int:
        """Return total number of chunks stored in the active workspace."""
        ws_id = get_current_workspace_id()
        if ws_id in self._cached_counts:
            return self._cached_counts[ws_id]
        try:
            if self._ensure_backend():
                raw = self._collection.get(
                    where={"workspace_id": ws_id},
                    include=[],
                )
                count = len(raw.get("ids") or [])
            else:
                conn = sqlite3.connect(str(self._fallback_db_path), timeout=30.0)
                try:
                    row = conn.execute(
                        "SELECT COUNT(*) FROM fallback_chunks WHERE collection_name = ? AND workspace_id = ?",
                        (self.collection_name, ws_id),
                    ).fetchone()
                    count = int(row[0]) if row else 0
                finally:
                    conn.close()
            self._cached_counts[ws_id] = count
            return count
        except Exception as exc:
            raise ChromaServiceError(f"Failed to count ChromaDB chunks: {exc}") from exc
