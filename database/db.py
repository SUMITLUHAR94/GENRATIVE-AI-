"""SQLite database access layer for Study Buddy with per-device workspace isolation."""

from __future__ import annotations

import contextvars
import json
try:
    import sqlite3
except ImportError:
    from pysqlite3 import dbapi2 as sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from config import DB_PATH

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_WORKSPACE_ID = "default"

_request_workspace_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_workspace_id", default=DEFAULT_WORKSPACE_ID
)


def get_current_workspace_id() -> str:
    """Return the active per-device workspace ID (defaults to 'default' outside HTTP requests)."""
    val = _request_workspace_var.get()
    return val if val else DEFAULT_WORKSPACE_ID


@contextmanager
def request_workspace(workspace_id: str | None) -> Iterator[None]:
    """Bind a per-device workspace ID for the lifetime of the current request."""
    cleaned = (workspace_id or "").strip() or DEFAULT_WORKSPACE_ID
    token = _request_workspace_var.set(cleaned)
    try:
        yield
    finally:
        _request_workspace_var.reset(token)


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class DatabaseError(Exception):
    """Raised when a database operation fails."""


class DatabaseManager:
    """Parameterized SQLite database manager scoped per device workspace."""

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

    _ALLOWED_TABLES = frozenset({
        "documents", "quizzes", "quiz_results", "quiz_answers",
        "chat_history", "app_settings", "user_accounts", "user_memories",
        "discover_threads", "study_schedules", "usage_counters",
    })

    @classmethod
    def _table_columns(cls, conn: sqlite3.Connection, table_name: str) -> set[str]:
        if table_name not in cls._ALLOWED_TABLES:
            raise DatabaseError(f"Disallowed table identifier: {table_name}")
        rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        return {str(r[1]) for r in rows}

    def _migrate_legacy_tables(self, conn: sqlite3.Connection) -> None:
        """Upgrade pre-workspace SQLite tables safely without losing existing local data."""
        for table in ("documents", "quizzes", "quiz_results", "chat_history", "app_settings"):
            cols = self._table_columns(conn, table)
            if not cols or "workspace_id" in cols:
                continue

            if table == "documents":
                conn.execute("PRAGMA foreign_keys = OFF;")
                conn.execute(
                    """
                    CREATE TABLE documents_new (
                        id TEXT PRIMARY KEY,
                        workspace_id TEXT NOT NULL DEFAULT 'default',
                        filename TEXT NOT NULL,
                        file_hash TEXT NOT NULL,
                        file_size INTEGER NOT NULL DEFAULT 0,
                        upload_date TEXT NOT NULL,
                        file_type TEXT NOT NULL,
                        processing_status TEXT NOT NULL DEFAULT 'pending',
                        page_count INTEGER NOT NULL DEFAULT 0,
                        chunk_count INTEGER NOT NULL DEFAULT 0,
                        UNIQUE(workspace_id, file_hash)
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO documents_new (
                        id, workspace_id, filename, file_hash, file_size,
                        upload_date, file_type, processing_status, page_count, chunk_count
                    )
                    SELECT id, 'default', filename, file_hash, file_size,
                           upload_date, file_type, processing_status, page_count, chunk_count
                    FROM documents
                    """
                )
                conn.execute("DROP TABLE documents;")
                conn.execute("ALTER TABLE documents_new RENAME TO documents;")
                conn.execute("PRAGMA foreign_keys = ON;")
            elif table == "app_settings":
                conn.execute(
                    """
                    CREATE TABLE app_settings_new (
                        workspace_id TEXT NOT NULL DEFAULT 'default',
                        key TEXT NOT NULL,
                        value TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (workspace_id, key)
                    )
                    """
                )
                conn.execute(
                    """
                    INSERT INTO app_settings_new (workspace_id, key, value, updated_at)
                    SELECT 'default', key, value, updated_at FROM app_settings
                    """
                )
                conn.execute("DROP TABLE app_settings;")
                conn.execute("ALTER TABLE app_settings_new RENAME TO app_settings;")
            else:
                conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN workspace_id TEXT NOT NULL DEFAULT 'default'"
                )

        acct_cols = self._table_columns(conn, "user_accounts")
        if acct_cols and "role" not in acct_cols:
            conn.execute("ALTER TABLE user_accounts ADD COLUMN role TEXT NOT NULL DEFAULT 'student'")

    def init_db(self) -> None:
        """Initialize SQLite schema from schema.sql and migrate legacy tables if needed."""
        if not SCHEMA_PATH.exists():
            raise DatabaseError(f"Schema file not found: {SCHEMA_PATH}")
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        try:
            with self.get_connection() as conn:
                conn.execute("PRAGMA journal_mode = WAL;")
                self._migrate_legacy_tables(conn)
                conn.executescript(schema_sql)
        except sqlite3.Error as exc:
            raise DatabaseError(f"Failed to initialize database: {exc}") from exc

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------
    def get_document_by_hash(self, file_hash: str) -> dict[str, Any] | None:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE workspace_id = ? AND file_hash = ?",
                (ws_id, file_hash),
            ).fetchone()
            return dict(row) if row else None

    def get_document_by_id(self, doc_id: str) -> dict[str, Any] | None:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE workspace_id = ? AND id = ?",
                (ws_id, doc_id),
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
        ws_id = get_current_workspace_id()
        upload_date = _utc_now_iso()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, workspace_id, filename, file_hash, file_size, upload_date,
                    file_type, processing_status, page_count, chunk_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    ws_id,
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
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            if page_count is not None and chunk_count is not None:
                conn.execute(
                    """
                    UPDATE documents
                    SET processing_status = ?, page_count = ?, chunk_count = ?
                    WHERE workspace_id = ? AND id = ?
                    """,
                    (status, page_count, chunk_count, ws_id, doc_id),
                )
            else:
                conn.execute(
                    "UPDATE documents SET processing_status = ? WHERE workspace_id = ? AND id = ?",
                    (status, ws_id, doc_id),
                )

    def count_documents(self, status: str | None = None) -> int:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            if status:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM documents WHERE workspace_id = ? AND processing_status = ?",
                    (ws_id, status),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM documents WHERE workspace_id = ?",
                    (ws_id,),
                ).fetchone()
            return int(row["cnt"]) if row else 0

    def list_documents(
        self,
        status: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        ws_id = get_current_workspace_id()
        query = "SELECT * FROM documents WHERE workspace_id = ?"
        params: list[Any] = [ws_id]
        if status:
            query += " AND processing_status = ?"
            params.append(status)
        query += " ORDER BY upload_date DESC"
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params.extend([max(1, int(limit)), max(0, int(offset))])
        with self.get_connection() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def delete_document(self, doc_id: str) -> bool:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM documents WHERE workspace_id = ? AND id = ?",
                (ws_id, doc_id),
            )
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
        ws_id = get_current_workspace_id()
        qid = quiz_id or str(uuid.uuid4())
        created_at = _utc_now_iso()
        questions_json = json.dumps(questions, ensure_ascii=False)
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO quizzes (
                    id, workspace_id, quiz_name, document_id, difficulty, total_questions,
                    questions_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    qid,
                    ws_id,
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
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            row = conn.execute(
                """
                SELECT q.*, d.filename AS document_name
                FROM quizzes q
                LEFT JOIN documents d ON q.document_id = d.id AND d.workspace_id = q.workspace_id
                WHERE q.workspace_id = ? AND q.id = ?
                """,
                (ws_id, quiz_id),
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
        ws_id = get_current_workspace_id()
        rid = result_id or str(uuid.uuid4())
        completed_at = _utc_now_iso()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO quiz_results (
                    id, workspace_id, quiz_id, total_questions, correct_answers,
                    wrong_answers, score_percentage, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    ws_id,
                    quiz_id,
                    total_questions,
                    correct_answers,
                    wrong_answers,
                    round(score_percentage, 2),
                    completed_at,
                ),
            )
            conn.executemany(
                """
                INSERT INTO quiz_answers (
                    id, result_id, question_id, selected_answer,
                    correct_answer, is_correct
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        str(uuid.uuid4()),
                        rid,
                        int(ans["question_id"]),
                        str(ans["selected_answer"]),
                        str(ans["correct_answer"]),
                        1 if ans["is_correct"] else 0,
                    )
                    for ans in answer_records
                ],
            )
        return rid

    def count_quiz_results(self) -> int:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM quiz_results WHERE workspace_id = ?",
                (ws_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def list_quiz_results(self, limit: int | None = None, offset: int = 0) -> list[dict[str, Any]]:
        ws_id = get_current_workspace_id()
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
            JOIN quizzes q ON qr.quiz_id = q.id AND q.workspace_id = qr.workspace_id
            LEFT JOIN documents d ON q.document_id = d.id AND d.workspace_id = qr.workspace_id
            WHERE qr.workspace_id = ?
            ORDER BY qr.completed_at DESC
        """
        params: list[Any] = [ws_id]
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params.extend([max(1, int(limit)), max(0, int(offset))])

        with self.get_connection() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            results: list[dict[str, Any]] = []
            for r in rows:
                item = dict(r)
                item["questions"] = json.loads(item["questions_json"])
                results.append(item)
            return results

    def get_quiz_result_details(self, result_id: str) -> dict[str, Any] | None:
        ws_id = get_current_workspace_id()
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
                JOIN quizzes q ON qr.quiz_id = q.id AND q.workspace_id = qr.workspace_id
                LEFT JOIN documents d ON q.document_id = d.id AND d.workspace_id = qr.workspace_id
                WHERE qr.workspace_id = ? AND qr.id = ?
                """,
                (ws_id, result_id),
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
        ws_id = get_current_workspace_id()
        msg_id = str(uuid.uuid4())
        created_at = _utc_now_iso()
        sources_json = json.dumps(sources or [], ensure_ascii=False)
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO chat_history (
                    id, workspace_id, session_id, user_message, ai_response,
                    document_id, sources_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    ws_id,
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
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            if session_id:
                rows = conn.execute(
                    """
                    SELECT * FROM chat_history
                    WHERE workspace_id = ? AND session_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (ws_id, session_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM chat_history
                    WHERE workspace_id = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (ws_id, limit),
                ).fetchall()
            history: list[dict[str, Any]] = []
            for r in reversed(rows):
                item = dict(r)
                item["sources"] = json.loads(item.get("sources_json") or "[]")
                history.append(item)
            return history

    def clear_chat_history(self, session_id: str | None = None) -> int:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            if session_id:
                cursor = conn.execute(
                    "DELETE FROM chat_history WHERE workspace_id = ? AND session_id = ?",
                    (ws_id, session_id),
                )
            else:
                cursor = conn.execute(
                    "DELETE FROM chat_history WHERE workspace_id = ?",
                    (ws_id,),
                )
            return cursor.rowcount

    # ------------------------------------------------------------------
    # App Settings (non-secret preferences)
    # ------------------------------------------------------------------
    def get_setting(self, key: str, default: str = "") -> str:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE workspace_id = ? AND key = ?",
                (ws_id, key),
            ).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        ws_id = get_current_workspace_id()
        updated_at = _utc_now_iso()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (workspace_id, key, value, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(workspace_id, key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = excluded.updated_at
                """,
                (ws_id, key, str(value), updated_at),
            )

    # ------------------------------------------------------------------
    # User Accounts (Firebase-authenticated profiles + SDA Access ID)
    # ------------------------------------------------------------------
    def get_user_account(self, uid: str) -> dict[str, Any] | None:
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM user_accounts WHERE uid = ?",
                (uid,),
            ).fetchone()
            return dict(row) if row else None

    def upsert_user_account(
        self,
        *,
        uid: str,
        workspace_id: str,
        display_name: str = "",
        email: str = "",
        phone_number: str = "",
        provider: str = "google",
        preferred_ai_provider: str | None = None,
    ) -> dict[str, Any]:
        """Create or update a verified user account, auto-provisioning an SDA Access ID once."""
        import secrets

        now = _utc_now_iso()
        with self.get_connection() as conn:
            existing = conn.execute(
                "SELECT * FROM user_accounts WHERE uid = ?",
                (uid,),
            ).fetchone()
            if existing is None:
                access_id = f"sda_{secrets.token_hex(12)}"
                pref_provider = (preferred_ai_provider or "auto").strip() or "auto"
                conn.execute(
                    """
                    INSERT INTO user_accounts (
                        uid, workspace_id, sda_access_id, display_name, email,
                        phone_number, provider, preferred_ai_provider, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid,
                        workspace_id,
                        access_id,
                        display_name.strip()[:120],
                        email.strip()[:160],
                        phone_number.strip()[:40],
                        provider.strip()[:40] or "google",
                        pref_provider[:40],
                        now,
                        now,
                    ),
                )
            else:
                new_name = display_name.strip()[:120] or str(existing["display_name"] or "")
                new_email = email.strip()[:160] or str(existing["email"] or "")
                new_phone = phone_number.strip()[:40] or str(existing["phone_number"] or "")
                new_provider = provider.strip()[:40] or str(existing["provider"] or "google")
                new_pref = (
                    (preferred_ai_provider or "").strip()[:40]
                    or str(existing["preferred_ai_provider"] or "auto")
                )
                conn.execute(
                    """
                    UPDATE user_accounts
                    SET display_name = ?, email = ?, phone_number = ?,
                        provider = ?, preferred_ai_provider = ?, updated_at = ?
                    WHERE uid = ?
                    """,
                    (new_name, new_email, new_phone, new_provider, new_pref, now, uid),
                )
            row = conn.execute(
                "SELECT * FROM user_accounts WHERE uid = ?",
                (uid,),
            ).fetchone()
            return dict(row) if row else {}

    def rotate_sda_access_id(self, uid: str) -> dict[str, Any] | None:
        """Issue a fresh personal SDA Access ID for an existing verified account."""
        import secrets

        now = _utc_now_iso()
        new_id = f"sda_{secrets.token_hex(12)}"
        with self.get_connection() as conn:
            cur = conn.execute(
                "UPDATE user_accounts SET sda_access_id = ?, updated_at = ? WHERE uid = ?",
                (new_id, now, uid),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM user_accounts WHERE uid = ?",
                (uid,),
            ).fetchone()
            return dict(row) if row else None

    # ------------------------------------------------------------------
    # AI User Memories (behavior, thinking style, language & goals)
    # ------------------------------------------------------------------
    _ALLOWED_MEMORY_CATEGORIES = frozenset({"behavior", "thinking", "language", "goal", "topic", "note"})

    def list_memories(self, active_only: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        ws_id = get_current_workspace_id()
        safe_limit = max(1, min(200, int(limit)))
        with self.get_connection() as conn:
            if active_only:
                rows = conn.execute(
                    """
                    SELECT id, workspace_id, category, title, content, source, is_active, created_at, updated_at
                    FROM user_memories
                    WHERE workspace_id = ? AND is_active = 1
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (ws_id, safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, workspace_id, category, title, content, source, is_active, created_at, updated_at
                    FROM user_memories
                    WHERE workspace_id = ?
                    ORDER BY is_active DESC, updated_at DESC
                    LIMIT ?
                    """,
                    (ws_id, safe_limit),
                ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                item = dict(r)
                item["is_active"] = bool(item.get("is_active"))
                out.append(item)
            return out

    def add_memory(
        self,
        *,
        content: str,
        category: str = "behavior",
        title: str = "",
        source: str = "manual",
    ) -> dict[str, Any]:
        ws_id = get_current_workspace_id()
        clean_content = str(content or "").strip()[:500]
        if not clean_content:
            return {}
        clean_cat = str(category or "behavior").strip().lower()
        if clean_cat not in self._ALLOWED_MEMORY_CATEGORIES:
            clean_cat = "behavior"
        clean_title = str(title or "").strip()[:80]
        clean_source = "auto" if str(source).lower() == "auto" else "manual"
        mem_id = str(uuid.uuid4())
        now = _utc_now_iso()
        with self.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO user_memories (
                    id, workspace_id, category, title, content, source, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (mem_id, ws_id, clean_cat, clean_title, clean_content, clean_source, now, now),
            )
            row = conn.execute(
                "SELECT * FROM user_memories WHERE workspace_id = ? AND id = ?",
                (ws_id, mem_id),
            ).fetchone()
            if not row:
                return {}
            item = dict(row)
            item["is_active"] = bool(item.get("is_active"))
            return item

    def update_memory(
        self,
        memory_id: str,
        *,
        content: str | None = None,
        category: str | None = None,
        title: str | None = None,
        is_active: bool | None = None,
    ) -> dict[str, Any] | None:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            existing = conn.execute(
                "SELECT * FROM user_memories WHERE workspace_id = ? AND id = ?",
                (ws_id, memory_id),
            ).fetchone()
            if not existing:
                return None
            new_content = (
                str(content).strip()[:500]
                if content is not None and str(content).strip()
                else str(existing["content"])
            )
            new_cat = (
                str(category).strip().lower()
                if category is not None and str(category).strip().lower() in self._ALLOWED_MEMORY_CATEGORIES
                else str(existing["category"])
            )
            new_title = str(title).strip()[:80] if title is not None else str(existing["title"])
            new_active = int(bool(is_active)) if is_active is not None else int(existing["is_active"])
            now = _utc_now_iso()
            conn.execute(
                """
                UPDATE user_memories
                SET category = ?, title = ?, content = ?, is_active = ?, updated_at = ?
                WHERE workspace_id = ? AND id = ?
                """,
                (new_cat, new_title, new_content, new_active, now, ws_id, memory_id),
            )
            row = conn.execute(
                "SELECT * FROM user_memories WHERE workspace_id = ? AND id = ?",
                (ws_id, memory_id),
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            item["is_active"] = bool(item.get("is_active"))
            return item

    def delete_memory(self, memory_id: str) -> bool:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM user_memories WHERE workspace_id = ? AND id = ?",
                (ws_id, memory_id),
            )
            return cur.rowcount > 0

    def clear_memories(self) -> int:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM user_memories WHERE workspace_id = ?",
                (ws_id,),
            )
            return int(cur.rowcount or 0)

    # ------------------------------------------------------------------
    # Per-User Discovery Threads & AI Chat History
    # ------------------------------------------------------------------
    def list_discover_threads(self, limit: int = 20) -> list[dict[str, Any]]:
        ws_id = get_current_workspace_id()
        safe_limit = max(1, min(50, int(limit)))
        with self.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, workspace_id, title, mode, messages_json, source_count, created_at, updated_at
                FROM discover_threads
                WHERE workspace_id = ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (ws_id, safe_limit),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                item = dict(r)
                try:
                    item["messages"] = json.loads(item.pop("messages_json", "[]") or "[]")
                except Exception:
                    item["messages"] = []
                out.append(item)
            return out

    def save_discover_thread(
        self,
        *,
        title: str,
        mode: str = "all",
        messages: list[dict[str, Any]] | None = None,
        source_count: int = 0,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        ws_id = get_current_workspace_id()
        clean_title = str(title or "").strip()[:180]
        if not clean_title:
            return {}
        clean_mode = str(mode or "all").strip().lower()[:24]
        safe_msgs = [
            {"role": str(m.get("role") or "user")[:16], "content": str(m.get("content") or "")[:4000]}
            for m in (messages or [])[-20:]
            if isinstance(m, dict) and str(m.get("content") or "").strip()
        ]
        msgs_json = json.dumps(safe_msgs, ensure_ascii=False)
        now = _utc_now_iso()
        tid = str(thread_id or "").strip()[:64] or str(uuid.uuid4())
        with self.get_connection() as conn:
            existing = conn.execute(
                "SELECT id FROM discover_threads WHERE workspace_id = ? AND id = ?",
                (ws_id, tid),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE discover_threads
                    SET title = ?, mode = ?, messages_json = ?, source_count = ?, updated_at = ?
                    WHERE workspace_id = ? AND id = ?
                    """,
                    (clean_title, clean_mode, msgs_json, max(0, int(source_count)), now, ws_id, tid),
                )
            else:
                new_tid = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO discover_threads (
                        id, workspace_id, title, mode, messages_json, source_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (new_tid, ws_id, clean_title, clean_mode, msgs_json, max(0, int(source_count)), now, now),
                )
                tid = new_tid
            row = conn.execute(
                "SELECT id, workspace_id, title, mode, messages_json, source_count, created_at, updated_at FROM discover_threads WHERE workspace_id = ? AND id = ?",
                (ws_id, tid),
            ).fetchone()
            if not row:
                return {}
            item = dict(row)
            item["messages"] = json.loads(item.pop("messages_json", "[]") or "[]")
            return item

    def delete_discover_thread(self, thread_id: str) -> bool:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM discover_threads WHERE workspace_id = ? AND id = ?",
                (ws_id, thread_id),
            )
            return cur.rowcount > 0

    def clear_discover_threads(self) -> int:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM discover_threads WHERE workspace_id = ?",
                (ws_id,),
            )
            return int(cur.rowcount or 0)

    # ------------------------------------------------------------------
    # Study Schedules (workspace-isolated per user)
    # ------------------------------------------------------------------
    @staticmethod
    def _deserialize_schedule(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        try:
            item["profile"] = json.loads(item.pop("profile_json", "{}") or "{}")
        except Exception:
            item["profile"] = {}
        try:
            item["blocks"] = json.loads(item.pop("blocks_json", "[]") or "[]")
        except Exception:
            item["blocks"] = []
        item["is_active"] = bool(item.get("is_active"))
        item["reminders_enabled"] = bool(item.get("reminders_enabled"))
        item["reminder_lead_min"] = int(item.get("reminder_lead_min") or 5)
        return item

    def list_study_schedules(self, limit: int = 12) -> list[dict[str, Any]]:
        ws_id = get_current_workspace_id()
        safe_limit = max(1, min(30, int(limit)))
        with self.get_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, workspace_id, title, strategy, profile_json, blocks_json,
                       is_active, reminders_enabled, reminder_lead_min, created_at, updated_at
                FROM study_schedules
                WHERE workspace_id = ?
                ORDER BY is_active DESC, updated_at DESC
                LIMIT ?
                """,
                (ws_id, safe_limit),
            ).fetchall()
            return [self._deserialize_schedule(r) for r in rows]

    def save_study_schedule(
        self,
        *,
        title: str,
        strategy: str = "",
        profile: dict[str, Any] | None = None,
        blocks: list[dict[str, Any]] | None = None,
        is_active: bool = True,
        reminders_enabled: bool = True,
        reminder_lead_min: int = 5,
    ) -> dict[str, Any]:
        ws_id = get_current_workspace_id()
        clean_title = str(title or "My Study Schedule").strip()[:80]
        clean_strategy = str(strategy or "").strip()[:200]
        lead = max(0, min(60, int(reminder_lead_min or 0)))
        now = _utc_now_iso()
        sid = str(uuid.uuid4())
        with self.get_connection() as conn:
            if is_active:
                conn.execute(
                    "UPDATE study_schedules SET is_active = 0 WHERE workspace_id = ?",
                    (ws_id,),
                )
            conn.execute(
                """
                INSERT INTO study_schedules (
                    id, workspace_id, title, strategy, profile_json, blocks_json,
                    is_active, reminders_enabled, reminder_lead_min, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    ws_id,
                    clean_title,
                    clean_strategy,
                    json.dumps(profile or {}, ensure_ascii=False),
                    json.dumps(blocks or [], ensure_ascii=False),
                    1 if is_active else 0,
                    1 if reminders_enabled else 0,
                    lead,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                """
                SELECT id, workspace_id, title, strategy, profile_json, blocks_json,
                       is_active, reminders_enabled, reminder_lead_min, created_at, updated_at
                FROM study_schedules WHERE workspace_id = ? AND id = ?
                """,
                (ws_id, sid),
            ).fetchone()
            return self._deserialize_schedule(row) if row else {}

    def update_study_schedule(
        self,
        schedule_id: str,
        *,
        is_active: bool | None = None,
        reminders_enabled: bool | None = None,
        reminder_lead_min: int | None = None,
    ) -> dict[str, Any] | None:
        ws_id = get_current_workspace_id()
        now = _utc_now_iso()
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT id FROM study_schedules WHERE workspace_id = ? AND id = ?",
                (ws_id, schedule_id),
            ).fetchone()
            if not row:
                return None
            if is_active is True:
                conn.execute(
                    "UPDATE study_schedules SET is_active = 0 WHERE workspace_id = ?",
                    (ws_id,),
                )
                conn.execute(
                    "UPDATE study_schedules SET is_active = 1, updated_at = ? WHERE workspace_id = ? AND id = ?",
                    (now, ws_id, schedule_id),
                )
            elif is_active is False:
                conn.execute(
                    "UPDATE study_schedules SET is_active = 0, updated_at = ? WHERE workspace_id = ? AND id = ?",
                    (now, ws_id, schedule_id),
                )
            if reminders_enabled is not None:
                conn.execute(
                    "UPDATE study_schedules SET reminders_enabled = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
                    (1 if reminders_enabled else 0, now, ws_id, schedule_id),
                )
            if reminder_lead_min is not None:
                lead = max(0, min(60, int(reminder_lead_min)))
                conn.execute(
                    "UPDATE study_schedules SET reminder_lead_min = ?, updated_at = ? WHERE workspace_id = ? AND id = ?",
                    (lead, now, ws_id, schedule_id),
                )
            updated = conn.execute(
                """
                SELECT id, workspace_id, title, strategy, profile_json, blocks_json,
                       is_active, reminders_enabled, reminder_lead_min, created_at, updated_at
                FROM study_schedules WHERE workspace_id = ? AND id = ?
                """,
                (ws_id, schedule_id),
            ).fetchone()
            return self._deserialize_schedule(updated) if updated else None

    def delete_study_schedule(self, schedule_id: str) -> bool:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            cur = conn.execute(
                "DELETE FROM study_schedules WHERE workspace_id = ? AND id = ?",
                (ws_id, schedule_id),
            )
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Daily Usage Counters (Free vs. Pro quota enforcement)
    # ------------------------------------------------------------------
    def get_daily_usage_map(self, usage_date: str) -> dict[str, int]:
        ws_id = get_current_workspace_id()
        with self.get_connection() as conn:
            rows = conn.execute(
                "SELECT feature, count FROM usage_counters WHERE workspace_id = ? AND usage_date = ?",
                (ws_id, usage_date),
            ).fetchall()
            return {str(r["feature"]): int(r["count"] or 0) for r in rows}

    def consume_daily_usage(self, usage_date: str, feature: str, limit: int) -> tuple[bool, int]:
        """Atomically increment counter if below daily limit; returns (allowed, current_count)."""
        ws_id = get_current_workspace_id()
        now = _utc_now_iso()
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT count FROM usage_counters WHERE workspace_id = ? AND usage_date = ? AND feature = ?",
                (ws_id, usage_date, feature),
            ).fetchone()
            current = int(row["count"] or 0) if row else 0
            if current >= int(limit):
                return False, current
            new_count = current + 1
            conn.execute(
                """
                INSERT INTO usage_counters (workspace_id, usage_date, feature, count, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(workspace_id, usage_date, feature) DO UPDATE SET
                    count = excluded.count,
                    updated_at = excluded.updated_at
                """,
                (ws_id, usage_date, feature, new_count, now),
            )
            return True, new_count




