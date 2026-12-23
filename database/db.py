"""SQLite database access layer for Study Buddy."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from config import DB_PATH

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class DatabaseError(Exception):
    """Raised when a database operation fails."""


class DatabaseManager:
    """Parameterized SQLite database manager for Study Buddy."""

    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    @contextmanager
    def get_connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a SQLite connection with foreign keys enabled and row factory set."""
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA temp_store = MEMORY;")
            conn.execute("PRAGMA cache_size = -8000;")
            yield conn
            conn.commit()
        except sqlite3.Error as exc:
            if conn is not None:
                conn.rollback()
            raise DatabaseError(f"Database operation failed: {exc}") from exc
        finally:
            if conn is not None:
                conn.close()

    def init_db(self) -> None:
        """Initialize SQLite schema from schema.sql."""
        if not SCHEMA_PATH.exists():
            raise DatabaseError(f"Schema file not found: {SCHEMA_PATH}")
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        try:
            with self.get_connection() as conn:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.executescript(schema_sql)
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to initialize database: {exc}") from exc

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------
    def get_document_by_hash(self, file_hash: str) -> dict[str, Any] | None:
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE file_hash = ?",
                (file_hash,),
            ).fetchone()
            return dict(row) if row else None

    def get_document_by_id(self, doc_id: str) -> dict[str, Any] | None:
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
            return dict(row) if row else None

    def insert_document(
        self,
        doc_id: str,
        filename: str,
        file_hash: str,
        file_size: int,
        file_type: str,
        processing_status: str = "completed",
        page_count: int = 0,
        chunk_count: int = 0,
    ) -> dict[str, Any]:
        upload_date = _utc_now_iso()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, filename, file_hash, file_size, upload_date,
                    file_type, processing_status, page_count, chunk_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    filename,
                    file_hash,
                    file_size,
                    upload_date,
                    file_type,
                    processing_status,
                    page_count,
                    chunk_count,
                ),
            )
        return self.get_document_by_id(doc_id) or {}

    def update_document_status(
        self,
        doc_id: str,
        status: str,
        page_count: int | None = None,
        chunk_count: int | None = None,
    ) -> None:
        with self.get_connection() as conn:
            if page_count is not None and chunk_count is not None:
                conn.execute(
                    """
                    UPDATE documents
                    SET processing_status = ?, page_count = ?, chunk_count = ?
                    WHERE id = ?
                    """,
                    (status, page_count, chunk_count, doc_id),
                )
            else:
                conn.execute(
                    "UPDATE documents SET processing_status = ? WHERE id = ?",
                    (status, doc_id),
                )

    def list_documents(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.get_connection() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM documents WHERE processing_status = ? ORDER BY upload_date DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM documents ORDER BY upload_date DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    def delete_document(self, doc_id: str) -> bool:
        with self.get_connection() as conn:
            cursor = conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Quizzes & Quiz Results
    # ------------------------------------------------------------------
    def create_quiz(
        self,
        quiz_name: str,
        document_id: str,
        difficulty: str,
        questions: list[dict[str, Any]],
        quiz_id: str | None = None,
    ) -> str:
        qid = quiz_id or str(uuid.uuid4())
        created_at = _utc_now_iso()
        questions_json = json.dumps(questions, ensure_ascii=False)
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO quizzes (
                    id, quiz_name, document_id, difficulty, total_questions,
                    questions_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    qid,
                    quiz_name,
                    document_id,
                    difficulty,
                    len(questions),
                    questions_json,
                    created_at,
                ),
            )
        return qid

    def get_quiz(self, quiz_id: str) -> dict[str, Any] | None:
        with self.get_connection() as conn:
            row = conn.execute(
                """
                SELECT q.*, d.filename AS document_name
                FROM quizzes q
                LEFT JOIN documents d ON q.document_id = d.id
                WHERE q.id = ?
                """,
                (quiz_id,),
            ).fetchone()
            if not row:
                return None
            data = dict(row)
            data["questions"] = json.loads(data["questions_json"])
            return data

    def save_quiz_result(
        self,
        quiz_id: str,
        total_questions: int,
        correct_answers: int,
        wrong_answers: int,
        score_percentage: float,
        answer_records: list[dict[str, Any]],
        result_id: str | None = None,
    ) -> str:
        rid = result_id or str(uuid.uuid4())
        completed_at = _utc_now_iso()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO quiz_results (
                    id, quiz_id, total_questions, correct_answers,
                    wrong_answers, score_percentage, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    quiz_id,
                    total_questions,
                    correct_answers,
                    wrong_answers,
                    round(score_percentage, 2),
                    completed_at,
                ),
            )
            for ans in answer_records:
                conn.execute(
                    """
                    INSERT INTO quiz_answers (
                        id, result_id, question_id, selected_answer,
                        correct_answer, is_correct
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        rid,
                        int(ans["question_id"]),
                        str(ans["selected_answer"]),
                        str(ans["correct_answer"]),
                        1 if ans["is_correct"] else 0,
                    ),
                )
        return rid

    def list_quiz_results(self, limit: int | None = None) -> list[dict[str, Any]]:
        query = """
            SELECT
                qr.id AS result_id,
                qr.quiz_id,
                qr.total_questions,
                qr.correct_answers,
                qr.wrong_answers,
                qr.score_percentage,
                qr.completed_at,
                q.quiz_name,
                q.document_id,
                q.difficulty,
                q.questions_json,
                COALESCE(d.filename, 'Deleted Document') AS document_name
            FROM quiz_results qr
            JOIN quizzes q ON qr.quiz_id = q.id
            LEFT JOIN documents d ON q.document_id = d.id
            ORDER BY qr.completed_at DESC
        """
        params: tuple[Any, ...] = ()
        if limit is not None:
            query += " LIMIT ?"
            params = (limit,)

        with self.get_connection() as conn:
            rows = conn.execute(query, params).fetchall()
            results: list[dict[str, Any]] = []
            for r in rows:
                item = dict(r)
                item["questions"] = json.loads(item["questions_json"])
                results.append(item)
            return results

    def get_quiz_result_details(self, result_id: str) -> dict[str, Any] | None:
        with self.get_connection() as conn:
            row = conn.execute(
                """
                SELECT
                    qr.id AS result_id,
                    qr.quiz_id,
                    qr.total_questions,
                    qr.correct_answers,
                    qr.wrong_answers,
                    qr.score_percentage,
                    qr.completed_at,
                    q.quiz_name,
                    q.document_id,
                    q.difficulty,
                    q.questions_json,
                    COALESCE(d.filename, 'Deleted Document') AS document_name
                FROM quiz_results qr
                JOIN quizzes q ON qr.quiz_id = q.id
                LEFT JOIN documents d ON q.document_id = d.id
                WHERE qr.id = ?
                """,
                (result_id,),
            ).fetchone()
            if not row:
                return None

            answers_rows = conn.execute(
                """
                SELECT * FROM quiz_answers
                WHERE result_id = ?
                ORDER BY question_id ASC
                """,
                (result_id,),
            ).fetchall()

            data = dict(row)
            data["questions"] = json.loads(data["questions_json"])
            data["answers"] = [dict(a) for a in answers_rows]
            return data

    # ------------------------------------------------------------------
    # Chat History
    # ------------------------------------------------------------------
    def save_chat_message(
        self,
        session_id: str,
        user_message: str,
        ai_response: str,
        document_id: str | None = None,
        sources: list[dict[str, Any]] | None = None,
    ) -> str:
        msg_id = str(uuid.uuid4())
        created_at = _utc_now_iso()
        sources_json = json.dumps(sources or [], ensure_ascii=False)
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO chat_history (
                    id, session_id, user_message, ai_response,
                    document_id, sources_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    session_id,
                    user_message,
                    ai_response,
                    document_id,
                    sources_json,
                    created_at,
                ),
            )
        return msg_id

    def get_chat_history(
        self, session_id: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        with self.get_connection() as conn:
            if session_id:
                rows = conn.execute(
                    """
                    SELECT * FROM chat_history
                    WHERE session_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (session_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM chat_history
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            history: list[dict[str, Any]] = []
            for r in reversed(rows):
                item = dict(r)
                item["sources"] = json.loads(item.get("sources_json") or "[]")
                history.append(item)
            return history

    def clear_chat_history(self, session_id: str | None = None) -> int:
        with self.get_connection() as conn:
            if session_id:
                cursor = conn.execute(
                    "DELETE FROM chat_history WHERE session_id = ?", (session_id,)
                )
            else:
                cursor = conn.execute("DELETE FROM chat_history")
            return cursor.rowcount

    # ------------------------------------------------------------------
    # App Settings (non-secret preferences)
    # ------------------------------------------------------------------
    def get_setting(self, key: str, default: str = "") -> str:
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?", (key,)
            ).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        updated_at = _utc_now_iso()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (key, str(value), updated_at),
            )
