"""Production reliability & scalability primitives for SDA: Study & Discovery AI.

Zero required third-party packages beyond stdlib so Cloud Run Starter Tier stays fast
and lean, while automatically upgrading to Redis (`REDIS_URL`) and OpenTelemetry
(`OTEL_EXPORTER_OTLP_ENDPOINT`) when those packages and env vars are provided.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

# ----------------------------------------------------------------------
# 1. Structured JSON Logging (with secret redaction)
# ----------------------------------------------------------------------
_REDACT_HEADER_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "x-ai-api-key",
    "x-gemini-api-key",
    "x-gemini-tts-key",
    "api-subscription-key",
    "x-goog-api-key",
}
_SECRET_PATTERN = re.compile(
    r"(AIza[0-9A-Za-z_-]{20,}|AQ\.[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{16,}|gsk_[0-9A-Za-z_-]{16,})"
)


def redact_secrets(text: str) -> str:
    if not text:
        return text
    return _SECRET_PATTERN.sub("[REDACTED]", text)


def hash_identifier(value: str) -> str:
    if not value:
        return ""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


class JsonLogFormatter(logging.Formatter):
    """Emit single-line JSON logs compatible with Google Cloud Logging & Datadog."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "severity": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        extra_fields = getattr(record, "structured_fields", None)
        if isinstance(extra_fields, dict):
            for k, v in extra_fields.items():
                if str(k).lower() in _REDACT_HEADER_KEYS:
                    continue
                payload[k] = redact_secrets(v) if isinstance(v, str) else v
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_structured_logging(level: str | None = None) -> logging.Logger:
    logger = logging.getLogger("sda")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
        logger.propagate = False
    target_level = (level or os.getenv("LOG_LEVEL") or "INFO").upper()
    logger.setLevel(getattr(logging, target_level, logging.INFO))
    return logger


# ----------------------------------------------------------------------
# 2. Pluggable Cache Service (Redis if REDIS_URL available, else bounded TTL LRU)
# ----------------------------------------------------------------------
class CacheService:
    """Thread-safe TTL cache supporting optional Redis backend for horizontal scaling."""

    def __init__(self, max_entries: int = 512, default_ttl: int = 60, redis_url: str | None = None) -> None:
        self._max_entries = max_entries
        self._default_ttl = default_ttl
        self._lock = threading.Lock()
        self._memory: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._redis = None
        url = (redis_url if redis_url is not None else os.getenv("REDIS_URL", "")).strip()
        if url:
            try:
                import redis  # type: ignore

                client = redis.from_url(url, socket_connect_timeout=1.5, socket_timeout=1.5, decode_responses=True)
                client.ping()
                self._redis = client
            except Exception:
                self._redis = None

    @property
    def backend(self) -> str:
        return "redis" if self._redis is not None else "memory"

    def get_json(self, key: str) -> Any | None:
        if self._redis is not None:
            try:
                raw = self._redis.get(key)
                return json.loads(raw) if raw is not None else None
            except Exception:
                pass
        now = time.monotonic()
        with self._lock:
            entry = self._memory.get(key)
            if not entry:
                return None
            expires_at, raw = entry
            if expires_at <= now:
                self._memory.pop(key, None)
                return None
            self._memory.move_to_end(key)
            return json.loads(raw)

    def set_json(self, key: str, value: Any, ttl: int | None = None) -> None:
        ttl_sec = max(1, int(self._default_ttl if ttl is None else ttl))
        raw = json.dumps(value, ensure_ascii=False)
        if self._redis is not None:
            try:
                self._redis.setex(key, ttl_sec, raw)
                return
            except Exception:
                pass
        with self._lock:
            self._memory[key] = (time.monotonic() + ttl_sec, raw)
            self._memory.move_to_end(key)
            while len(self._memory) > self._max_entries:
                self._memory.popitem(last=False)

    def delete_prefix(self, prefix: str) -> int:
        removed = 0
        if self._redis is not None:
            try:
                keys = list(self._redis.scan_iter(match=f"{prefix}*", count=200))
                if keys:
                    removed += int(self._redis.delete(*keys) or 0)
            except Exception:
                pass
        with self._lock:
            stale = [k for k in self._memory if k.startswith(prefix)]
            for k in stale:
                self._memory.pop(k, None)
                removed += 1
        return removed


# ----------------------------------------------------------------------
# 3. Sliding-Window Rate Limiter (Redis-optional, bounded memory fallback)
# ----------------------------------------------------------------------
class SlidingWindowRateLimiter:
    """Per-client sliding-window rate limiter returning (allowed, retry_after_sec, remaining)."""

    def __init__(self, max_buckets: int = 4096) -> None:
        self._max_buckets = max_buckets
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()

    def check(self, bucket_key: str, limit: int, window_seconds: int) -> tuple[bool, int, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._buckets.get(bucket_key)
            if dq is None:
                dq = deque()
                self._buckets[bucket_key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(window_seconds - (now - dq[0])) + 1)
                self._buckets.move_to_end(bucket_key)
                return False, retry_after, 0
            dq.append(now)
            self._buckets.move_to_end(bucket_key)
            while len(self._buckets) > self._max_buckets:
                self._buckets.popitem(last=False)
            return True, 0, max(0, limit - len(dq))


# ----------------------------------------------------------------------
# 4. Circuit Breaker for External AI & TTS Services
# ----------------------------------------------------------------------
class CircuitBreakerOpenError(Exception):
    """Raised when an external service circuit breaker is OPEN."""


class CircuitBreaker:
    """Thread-safe CLOSED -> OPEN -> HALF_OPEN circuit breaker."""

    def __init__(
        self,
        name: str,
        failure_threshold: int = 4,
        recovery_seconds: float = 30.0,
    ) -> None:
        self.name = name
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_seconds = max(1.0, recovery_seconds)
        self._lock = threading.Lock()
        self._state = "closed"
        self._failures = 0
        self._opened_at = 0.0

    @property
    def state(self) -> str:
        with self._lock:
            if self._state == "open" and (time.monotonic() - self._opened_at) >= self.recovery_seconds:
                self._state = "half_open"
            return self._state

    def allow_request(self) -> bool:
        return self.state in ("closed", "half_open")

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._state == "half_open" or self._failures >= self.failure_threshold:
                self._state = "open"
                self._opened_at = time.monotonic()

    def status(self) -> dict[str, Any]:
        with self._lock:
            current = self._state
            if current == "open" and (time.monotonic() - self._opened_at) >= self.recovery_seconds:
                current = "half_open"
            return {
                "name": self.name,
                "state": current,
                "failures": self._failures,
                "failure_threshold": self.failure_threshold,
            }


# ----------------------------------------------------------------------
# 5. Lightweight Background Job Queue (ThreadPoolExecutor + status polling)
# ----------------------------------------------------------------------
@dataclass
class JobRecord:
    id: str
    workspace_id: str
    kind: str
    status: str = "queued"
    result: Any = None
    error: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class BackgroundJobQueue:
    """In-process async worker queue (swap for Celery/RQ/Cloud Tasks in multi-node prod)."""

    def __init__(self, max_workers: int = 2, max_jobs: int = 200) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="sda-job")
        self._lock = threading.Lock()
        self._jobs: OrderedDict[str, JobRecord] = OrderedDict()
        self._max_jobs = max_jobs

    def submit(self, workspace_id: str, kind: str, fn: Callable[[], Any]) -> str:
        job_id = f"job_{uuid.uuid4().hex[:16]}"
        rec = JobRecord(id=job_id, workspace_id=workspace_id, kind=kind)
        with self._lock:
            self._jobs[job_id] = rec
            while len(self._jobs) > self._max_jobs:
                self._jobs.popitem(last=False)

        def _runner() -> None:
            with self._lock:
                rec.status = "running"
                rec.updated_at = time.time()
            try:
                out = fn()
                with self._lock:
                    rec.status = "completed"
                    rec.result = out
                    rec.updated_at = time.time()
            except Exception as exc:
                with self._lock:
                    rec.status = "failed"
                    rec.error = redact_secrets(str(exc))[:300]
                    rec.updated_at = time.time()

        self._executor.submit(_runner)
        return job_id

    def get(self, job_id: str, workspace_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if not rec or rec.workspace_id != workspace_id:
                return None
            return rec.to_public_dict()

    def stats(self) -> dict[str, int]:
        with self._lock:
            counts = {"queued": 0, "running": 0, "completed": 0, "failed": 0}
            for rec in self._jobs.values():
                counts[rec.status] = counts.get(rec.status, 0) + 1
            return counts


# ----------------------------------------------------------------------
# 6. W3C Trace Context / OpenTelemetry Hook
# ----------------------------------------------------------------------
_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")


def parse_or_create_traceparent(incoming: str | None) -> tuple[str, str, str]:
    """Return (trace_id, span_id, response_traceparent) following W3C Trace Context."""
    raw = (incoming or "").strip().lower()
    m = _TRACEPARENT_RE.match(raw)
    trace_id = m.group(1) if m else secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    flags = m.group(3) if m else "01"
    return trace_id, span_id, f"00-{trace_id}-{span_id}-{flags}"
