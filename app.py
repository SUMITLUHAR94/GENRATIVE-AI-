"""Study Buddy – AI EdTech Tutor Starlette Web API & Static Frontend Server."""

from __future__ import annotations

import asyncio
import gzip
import os
import re
import secrets
import threading
import time

try:
    import sqlite3
except ImportError:
    from pysqlite3 import dbapi2 as sqlite3  # type: ignore
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

try:
    import brotli as _brotli  # type: ignore
except ImportError:
    _brotli = None

from config import (
    AI_PROVIDERS,
    APP_SUBTITLE,
    APP_TITLE,
    APP_VERSION,
    BASE_DIR,
    CHROMA_DIR,
    DB_PATH,
    DEFAULT_GEMINI_MODEL,
    GLOBAL_DIFFICULTIES,
    MAX_UPLOAD_SIZE_BYTES,
    MAX_UPLOAD_SIZE_MB,
    NAV_PAGES,
    QUIZ_DIFFICULTIES,
    QUIZ_QUESTION_COUNTS,
    SUMMARY_TYPES,
    get_gemini_api_key,
    get_public_ai_providers,
    get_sarvam_api_key,
)
from database.db import DatabaseManager, get_current_workspace_id, request_workspace
from services.analytics_service import AnalyticsService
from services.auth_service import (
    get_current_user,
    has_role,
    load_firebase_client_config,
    request_user,
    verify_firebase_id_token,
    workspace_id_for_uid,
)
from services.reliability import (
    BackgroundJobQueue,
    CacheService,
    SlidingWindowRateLimiter,
    configure_structured_logging,
    hash_identifier,
    parse_or_create_traceparent,
)
from services.chroma_service import ChromaService
from services.discovery_service import DiscoveryService
from services.plan_service import check_and_consume_quota, get_plan_status, set_workspace_plan
from services.memory_service import (
    ALLOWED_UI_LANGS,
    LANGUAGE_CATALOG,
    build_memory_prompt_block,
    get_recommended_languages,
    observe_user_message,
)
from services.document_service import (
    DocumentProcessingError,
    DocumentService,
    DuplicateDocumentError,
)
from services.embedding_service import EmbeddingService
from services.gemini_service import (
    GeminiConfigurationError,
    GeminiService,
    request_ai_config,
    request_gemini_key,
)
from services.quiz_service import QuizService, QuizServiceError
from services.rag_service import RAGService, RAGServiceError
from services.summary_service import SummaryService, SummaryServiceError
from services.voice_service import VoiceService, VoiceServiceError
from utils.pdf_exporter import build_summary_pdf, build_summary_pdf_filename
from utils.prompts import (
    SUMMARY_SECTION_LABELS,
    build_multilingual_prompt_rule,
    infer_difficulty_from_prompt,
    infer_summary_sections_from_prompt,
    infer_summary_type_from_prompt,
)
from utils.validators import ValidationError, extract_json_payload, validate_api_key_format

STUDY_HTML_PATH = BASE_DIR / "study.html"
DISCOVER_HTML_PATH = BASE_DIR / "discover.html"

_logger = configure_structured_logging()
_cache = CacheService(max_entries=512, default_ttl=45)
_rate_limiter = SlidingWindowRateLimiter()
_job_queue = BackgroundJobQueue(max_workers=2)
_RATE_LIMIT_GENERAL = max(30, int(os.getenv("RATE_LIMIT_GENERAL", "300")))
_RATE_LIMIT_AI = max(10, int(os.getenv("RATE_LIMIT_AI", "60")))
_RATE_LIMIT_WINDOW_SEC = 60


def _invalidate_workspace_cache(ws_id: str) -> None:
    _cache.delete_prefix(f"ws:{ws_id}:")


@dataclass
class ServiceContainer:
    """Shared service container backing all API endpoints."""

    db: DatabaseManager
    embedding_service: EmbeddingService
    chroma_service: ChromaService
    document_service: DocumentService
    analytics_service: AnalyticsService
    gemini_service: GeminiService
    summary_service: SummaryService
    quiz_service: QuizService
    rag_service: RAGService
    voice_service: VoiceService = field(default_factory=VoiceService)
    discovery_service: DiscoveryService | None = None


def build_services(
    db_path: Path | str = DB_PATH,
    chroma_dir: Path | str = CHROMA_DIR,
) -> ServiceContainer:
    """Initialize relational DB, vector store, embeddings, and AI services."""
    db = DatabaseManager(db_path=db_path)
    embedding_service = EmbeddingService()
    chroma_service = ChromaService(persist_directory=chroma_dir)
    document_service = DocumentService(
        db=db,
        embedding_service=embedding_service,
        chroma_service=chroma_service,
    )
    analytics_service = AnalyticsService(db=db)
    gemini_service = GeminiService()
    summary_service = SummaryService(
        document_service=document_service,
        gemini_service=gemini_service,
    )
    quiz_service = QuizService(
        db=db,
        document_service=document_service,
        gemini_service=gemini_service,
    )
    rag_service = RAGService(
        db=db,
        embedding_service=embedding_service,
        chroma_service=chroma_service,
        gemini_service=gemini_service,
    )
    discovery_service = DiscoveryService(
        gemini_service=gemini_service,
        rag_service=rag_service,
    )
    return ServiceContainer(
        db=db,
        embedding_service=embedding_service,
        chroma_service=chroma_service,
        document_service=document_service,
        analytics_service=analytics_service,
        gemini_service=gemini_service,
        summary_service=summary_service,
        quiz_service=quiz_service,
        rag_service=rag_service,
        voice_service=VoiceService(),
        discovery_service=discovery_service,
    )


def _get_services(request: Request) -> ServiceContainer:
    if not hasattr(request.app.state, "services") or request.app.state.services is None:
        request.app.state.services = build_services()
    return request.app.state.services


def _read_preferences(services: ServiceContainer) -> dict[str, Any]:
    db = services.db
    diff = db.get_setting("default_difficulty", "Intermediate")
    if diff not in GLOBAL_DIFFICULTIES:
        diff = "Intermediate"
    theme = db.get_setting("theme", "Light")
    if theme not in ("Light", "Dark"):
        theme = "Light"
    ui_scale = db.get_setting("ui_scale", "normal")
    if ui_scale not in ("compact", "normal", "large"):
        ui_scale = "normal"
    raw_status = services.gemini_service.active_status() if hasattr(services.gemini_service, "active_status") else None
    configured = bool(services.gemini_service.is_configured())
    model_name = str(services.gemini_service.model_name or DEFAULT_GEMINI_MODEL)
    ai_status = dict(raw_status) if isinstance(raw_status, dict) else {
        "configured": configured,
        "provider": "gemini" if configured else "auto",
        "provider_name": "SDA AI",
        "model": model_name,
        "source": "inbuilt" if configured else "none",
    }
    if ai_status.get("source") in ("inbuilt", "none", None, ""):
        ai_status["provider_name"] = "SDA AI"
    pref_lang = str(db.get_setting("preferred_language", "en") or "en").strip().lower()
    if pref_lang not in ALLOWED_UI_LANGS:
        pref_lang = "en"
    return {
        "default_difficulty": diff,
        "theme": theme,
        "ui_scale": ui_scale,
        "preferred_language": pref_lang,
        "recommended_languages": get_recommended_languages(db, limit=4),
        "language_catalog": LANGUAGE_CATALOG,
        "gemini_configured": configured,
        "gemini_model": model_name,
        "ai_status": ai_status,
        "gemini_tts_configured": bool(get_gemini_api_key()),
        "sarvam_configured": bool(get_sarvam_api_key()),
    }


def _get_or_create_account_payload(
    services: ServiceContainer,
    *,
    display_name: str = "",
    email: str = "",
    phone_number: str = "",
    preferred_ai_provider: str | None = None,
) -> dict[str, Any] | None:
    user = get_current_user()
    if user is None:
        return None
    ws_id = workspace_id_for_uid(user.uid)
    row = services.db.upsert_user_account(
        uid=user.uid,
        workspace_id=ws_id,
        display_name=display_name or user.name,
        email=user.email or email,
        phone_number=user.phone_number or phone_number,
        provider=user.sign_in_provider,
        preferred_ai_provider=preferred_ai_provider,
    )
    return {
        "uid": row.get("uid", user.uid),
        "sda_access_id": row.get("sda_access_id", ""),
        "display_name": row.get("display_name", user.name),
        "email": row.get("email", user.email),
        "phone_number": row.get("phone_number", user.phone_number),
        "picture": user.picture,
        "provider": row.get("provider", user.sign_in_provider),
        "preferred_ai_provider": row.get("preferred_ai_provider", "auto"),
        "created_at": row.get("created_at", ""),
    }


def _build_chunk_flashcards(
    chunks: list[dict[str, Any]], filename: str, limit: int = 8
) -> list[dict[str, str]]:
    """Build study flashcards directly from note chunks when Gemini is unavailable."""
    cards: list[dict[str, str]] = []
    for chunk in chunks[:limit]:
        text = (chunk.get("text") or "").strip()
        if not text:
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.strip()) > 20]
        front = sentences[0] if sentences else text[:150]
        back = " ".join(sentences[1:3]) if len(sentences) > 1 else text[:280]
        page_num = int(chunk.get("metadata", {}).get("page_number", 1) or 1)
        cards.append(
            {
                "front": f"[{filename} · p.{page_num}] {front}",
                "back": back,
                "topic": f"Page {page_num}",
            }
        )
    return cards


async def _parse_json(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ----------------------------------------------------------------------
# Page & Bootstrap Endpoints
# ----------------------------------------------------------------------
async def index_page(request: Request) -> FileResponse:
    return FileResponse(
        STUDY_HTML_PATH,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


async def discover_page(request: Request) -> FileResponse:
    return FileResponse(
        DISCOVER_HTML_PATH,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


async def favicon_empty(request: Request) -> Response:
    return Response(status_code=204)


_STATIC_DIR = BASE_DIR / "static"
_ALLOWED_STATIC_FILES = {
    "manifest.json": "application/manifest+json",
    "sw.js": "application/javascript",
    "icon-192.png": "image/png",
    "icon-192.webp": "image/webp",
    "icon-512.png": "image/png",
    "icon-maskable-192.png": "image/png",
    "icon-maskable-512.png": "image/png",
    "assetlinks.json": "application/json",
}
_PUBLIC_SITE_URL = "https://sda-kd.cloud.run"


async def assetlinks_json(request: Request) -> FileResponse:
    return FileResponse(
        _STATIC_DIR / "assetlinks.json",
        media_type="application/json",
        headers={"Cache-Control": "public, max-age=3600"},
    )


async def download_android_apk(request: Request) -> Response:
    apk_path = _STATIC_DIR / "SDA-Study-Discovery-AI.apk"
    if not apk_path.is_file():
        return Response("Android APK not available on this server.", status_code=404)
    return FileResponse(
        apk_path,
        media_type="application/vnd.android.package-archive",
        filename="SDA-Study-Discovery-AI.apk",
        headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


async def app_auth_page(request: Request) -> Response:
    auth_path = _STATIC_DIR / "app-auth.html"
    if not auth_path.is_file():
        return Response("Auth bridge page not found.", status_code=404)
    return FileResponse(
        auth_path,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


async def manifest_json(request: Request) -> FileResponse:
    return FileResponse(
        _STATIC_DIR / "manifest.json",
        media_type="application/manifest+json",
        headers={"Cache-Control": "public, max-age=3600"},
    )


async def service_worker_js(request: Request) -> FileResponse:
    return FileResponse(
        _STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


async def static_asset(request: Request) -> Response:
    name = str(request.path_params.get("filename") or "")
    mime = _ALLOWED_STATIC_FILES.get(name)
    if not mime:
        return Response(status_code=404)
    path = _STATIC_DIR / name
    if not path.is_file():
        return Response(status_code=404)
    return FileResponse(path, media_type=mime, headers={"Cache-Control": "public, max-age=86400"})


async def robots_txt(request: Request) -> Response:
    body = f"User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {_PUBLIC_SITE_URL}/sitemap.xml\n"
    return Response(content=body, media_type="text/plain; charset=utf-8")


async def sitemap_xml(request: Request) -> Response:
    entries = [
        ("/", "weekly", "1.0"),
        ("/discover", "weekly", "0.9"),
        ("/pricing", "weekly", "0.8"),
        ("/contact", "monthly", "0.6"),
        ("/privacy", "monthly", "0.5"),
        ("/terms", "monthly", "0.5"),
        ("/refund", "monthly", "0.4"),
    ]
    urls_xml = "\n".join(
        "  <url>\n"
        f"    <loc>{_PUBLIC_SITE_URL}{path}</loc>\n"
        f"    <changefreq>{freq}</changefreq>\n"
        f"    <priority>{prio}</priority>\n"
        "  </url>"
        for path, freq, prio in entries
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls_xml}\n"
        "</urlset>\n"
    )
    return Response(content=xml, media_type="application/xml; charset=utf-8")


async def privacy_page(request: Request) -> Response:
    from utils.legal_pages import render_privacy_page
    return Response(content=render_privacy_page(), media_type="text/html; charset=utf-8")


async def terms_page(request: Request) -> Response:
    from utils.legal_pages import render_terms_page
    return Response(content=render_terms_page(), media_type="text/html; charset=utf-8")


async def refund_page(request: Request) -> Response:
    from utils.legal_pages import render_refund_page
    return Response(content=render_refund_page(), media_type="text/html; charset=utf-8")


async def contact_page(request: Request) -> Response:
    from utils.legal_pages import render_contact_page
    return Response(content=render_contact_page(), media_type="text/html; charset=utf-8")


async def pricing_page(request: Request) -> Response:
    from utils.legal_pages import render_pricing_page
    return Response(content=render_pricing_page(), media_type="text/html; charset=utf-8")


def _enforce_quota(services: ServiceContainer, feature: str) -> JSONResponse | None:
    allowed, info = check_and_consume_quota(services.db, feature)
    if not allowed:
        return JSONResponse(info, status_code=429)
    return None


async def api_plan_status(request: Request) -> JSONResponse:
    services = _get_services(request)
    return JSONResponse(get_plan_status(services.db))


async def api_admin_set_plan(request: Request) -> JSONResponse:
    user = get_current_user()
    if not has_role(user, "admin"):
        return JSONResponse({"error": "Admin access required."}, status_code=403)
    services = _get_services(request)
    body = await _parse_json(request)
    target_ws = str(body.get("workspace_id") or "").strip() or get_current_workspace_id()
    plan_id = str(body.get("plan") or "free").strip().lower()
    dur = body.get("duration_days")
    try:
        with request_workspace(target_ws):
            updated = set_workspace_plan(services.db, plan_id, int(dur) if dur is not None else None)
        return JSONResponse({"workspace_id": target_ws, **updated})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def google_site_verification(request: Request) -> FileResponse:
    return FileResponse(
        _STATIC_DIR / "googlea34499d893ddd3c4.html",
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "public, max-age=3600"},
    )


async def api_bootstrap(request: Request) -> JSONResponse:
    services = _get_services(request)
    return JSONResponse(
        {
            "app": {
                "title": APP_TITLE,
                "subtitle": APP_SUBTITLE,
                "version": APP_VERSION,
            },
            "config": {
                "nav_pages": NAV_PAGES,
                "global_difficulties": GLOBAL_DIFFICULTIES,
                "quiz_difficulties": QUIZ_DIFFICULTIES,
                "quiz_question_counts": QUIZ_QUESTION_COUNTS,
                "summary_types": SUMMARY_TYPES,
                "max_upload_size_mb": MAX_UPLOAD_SIZE_MB,
                "ai_providers": get_public_ai_providers(),
                "firebase": load_firebase_client_config(),
            },
            "account": _get_or_create_account_payload(services),
            "preferences": _read_preferences(services),
            "plan": get_plan_status(services.db),
            "dashboard": services.analytics_service.get_dashboard_summary(),
            "documents": services.document_service.list_documents(),
        }
    )


async def api_dashboard(request: Request) -> JSONResponse:
    services = _get_services(request)
    ws_id = get_current_workspace_id()
    cache_key = f"ws:{ws_id}:dashboard"
    cached = _cache.get_json(cache_key)
    if cached is not None:
        return JSONResponse(cached, headers={"X-Cache": "HIT"})
    payload = services.analytics_service.get_dashboard_summary()
    _cache.set_json(cache_key, payload, ttl=45)
    return JSONResponse(payload, headers={"X-Cache": "MISS"})


# ----------------------------------------------------------------------
# Document Endpoints
# ----------------------------------------------------------------------
async def api_list_documents(request: Request) -> JSONResponse:
    services = _get_services(request)
    raw_limit = request.query_params.get("limit")
    raw_offset = request.query_params.get("offset", "0")
    try:
        offset = max(0, int(raw_offset))
    except (TypeError, ValueError):
        offset = 0
    if raw_limit is not None:
        try:
            limit = max(1, min(100, int(raw_limit)))
        except (TypeError, ValueError):
            limit = 20
        total = services.db.count_documents()
        docs = services.db.list_documents(limit=limit, offset=offset)
        return JSONResponse({
            "documents": docs,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + len(docs)) < total,
        })
    docs = services.document_service.list_documents()
    return JSONResponse({
        "documents": docs,
        "total": len(docs),
        "limit": len(docs),
        "offset": 0,
        "has_more": False,
    })


async def api_upload_documents(request: Request) -> JSONResponse:
    services = _get_services(request)
    quota_err = _enforce_quota(services, "uploads")
    if quota_err is not None:
        return quota_err
    try:
        form = await request.form()
    except Exception as exc:
        return JSONResponse({"error": f"Invalid upload request: {exc}"}, status_code=400)
    files = form.getlist("files")
    if not files:
        single = form.get("file")
        if single is not None:
            files = [single]

    if not files:
        return JSONResponse({"error": "No files selected for upload."}, status_code=400)

    uploaded_records: list[dict[str, Any]] = []
    warnings: list[str] = []
    errors: list[str] = []
    sem = asyncio.Semaphore(3)

    req_gemini_key = (
        request.headers.get("x-gemini-api-key")
        or request.headers.get("x-gemini-tts-key")
        or ""
    ).strip()
    if not req_gemini_key:
        req_prov = (request.headers.get("x-ai-provider") or "").strip().lower()
        req_key = (request.headers.get("x-ai-api-key") or "").strip()
        if req_key and (req_prov in ("", "gemini", "auto") or req_key.startswith(("AIza", "AQ."))):
            req_gemini_key = req_key
    if not req_gemini_key:
        req_gemini_key = get_gemini_api_key()

    async def _ingest_one(item: Any) -> tuple[str, Any]:
        filename = getattr(item, "filename", None) or "note.txt"
        item_size = getattr(item, "size", None)
        if isinstance(item_size, int) and item_size > MAX_UPLOAD_SIZE_BYTES:
            return (
                "error",
                f"File '{filename}' exceeds the maximum upload size of {MAX_UPLOAD_SIZE_MB} MB.",
            )
        file_bytes = await item.read()
        async with sem:
            try:
                try:
                    record = await run_in_threadpool(
                        services.document_service.process_upload,
                        filename=filename,
                        file_bytes=file_bytes,
                        gemini_api_key=req_gemini_key or None,
                    )
                except TypeError:
                    record = await run_in_threadpool(
                        services.document_service.process_upload,
                        filename=filename,
                        file_bytes=file_bytes,
                    )
                det_lang = record.get("detected_language") if isinstance(record, dict) else ""
                if det_lang and "latin" not in det_lang.lower() and "english" not in det_lang.lower():
                    try:
                        observe_user_message(services.db, f"Uploaded PDF in {det_lang}")
                    except Exception:
                        pass
                return ("ok", record)
            except DuplicateDocumentError as exc:
                return ("warning", str(exc))
            except (ValidationError, DocumentProcessingError) as exc:
                return ("error", str(exc))
            except Exception as exc:
                return ("error", f"Unexpected error for '{filename}': {exc}")

    results = await asyncio.gather(*(_ingest_one(item) for item in files))
    for kind, payload in results:
        if kind == "ok":
            uploaded_records.append(payload)
        elif kind == "warning":
            warnings.append(payload)
        else:
            errors.append(payload)

    if uploaded_records:
        _invalidate_workspace_cache(get_current_workspace_id())

    status = 200 if uploaded_records or (warnings and not errors) else 400
    return JSONResponse(
        {
            "uploaded": uploaded_records,
            "warnings": warnings,
            "errors": errors,
            "documents": services.document_service.list_documents(),
        },
        status_code=status,
    )


async def api_delete_document(request: Request) -> JSONResponse:
    services = _get_services(request)
    doc_id = request.path_params["doc_id"]
    deleted = services.document_service.delete_document(doc_id)
    if not deleted:
        return JSONResponse({"error": "Document not found."}, status_code=404)
    _invalidate_workspace_cache(get_current_workspace_id())
    return JSONResponse(
        {"deleted": True, "documents": services.document_service.list_documents()}
    )


async def api_document_chunks(request: Request) -> JSONResponse:
    services = _get_services(request)
    doc_id = request.path_params["doc_id"]
    doc = services.db.get_document_by_id(doc_id)
    if not doc:
        return JSONResponse({"error": "Document not found."}, status_code=404)

    chunks = services.chroma_service.get_document_chunks(doc_id)
    pages_map: dict[int, list[dict[str, Any]]] = {}
    for ch in chunks:
        page_num = int(ch.get("metadata", {}).get("page_number", 1) or 1)
        pages_map.setdefault(page_num, []).append(
            {
                "text": ch.get("text", ""),
                "page_number": page_num,
                "chunk_index": int(ch.get("metadata", {}).get("chunk_index", 0) or 0),
            }
        )

    pages = [
        {"page_number": p, "chunks": pages_map[p]}
        for p in sorted(pages_map.keys())
    ]
    return JSONResponse({"document": doc, "pages": pages})


# ----------------------------------------------------------------------
# AI Summary Endpoint
# ----------------------------------------------------------------------
async def api_generate_summary(request: Request) -> JSONResponse:
    services = _get_services(request)
    body = await _parse_json(request)
    doc_id = str(body.get("document_id", "")).strip()
    raw_summary_type = str(body.get("summary_type", "")).strip()
    user_prompt = str(body.get("user_prompt", "")).strip()
    summary_type = (
        infer_summary_type_from_prompt(user_prompt)
        if not raw_summary_type or raw_summary_type == "Auto" or user_prompt
        else raw_summary_type
    )
    raw_diff = str(body.get("difficulty", "")).strip()
    difficulty = (
        infer_difficulty_from_prompt(user_prompt)
        if not raw_diff or raw_diff == "Auto" or user_prompt
        else raw_diff
    )
    inferred_sections = infer_summary_sections_from_prompt(user_prompt)
    auto_sections = str(body.get("sections_mode", "")).strip() == "Auto" or bool(user_prompt)
    section_flags = {
        key: (
            inferred_sections[key]
            if auto_sections or key not in body or body.get(key) is None
            else bool(body[key])
        )
        for key, _ in SUMMARY_SECTION_LABELS
    }
    included_sections = [label for key, label in SUMMARY_SECTION_LABELS if section_flags[key]]

    if not doc_id:
        return JSONResponse({"error": "Please select a study document."}, status_code=400)
    quota_err = _enforce_quota(services, "summaries")
    if quota_err is not None:
        return quota_err

    try:
        doc = services.db.get_document_by_id(doc_id)
        content = await run_in_threadpool(
            services.summary_service.generate_summary,
            document_id=doc_id,
            summary_type=summary_type,
            difficulty=difficulty,
            **section_flags,
            user_prompt=user_prompt,
        )
        return JSONResponse(
            {
                "document_id": doc_id,
                "filename": doc["filename"] if doc else "study_notes",
                "summary_type": summary_type,
                "adapted_summary_type": summary_type,
                "difficulty": difficulty,
                "adapted_difficulty": difficulty,
                "adapted_sections": section_flags,
                "included_sections": included_sections,
                "content": content,
            }
        )
    except (SummaryServiceError, GeminiConfigurationError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Could not generate summary: {exc}"}, status_code=500)


async def api_export_summary_pdf(request: Request) -> Response:
    body = await _parse_json(request)
    content = str(body.get("content", "")).strip()
    document_name = str(body.get("document_name", "")).strip() or "Study Notes"
    summary_type = str(body.get("summary_type", "")).strip() or "AI Summary"
    difficulty = str(body.get("difficulty", "")).strip() or "Intermediate"

    if not content:
        return JSONResponse({"error": "No summary content provided to export."}, status_code=400)

    pdf_bytes = await run_in_threadpool(
        build_summary_pdf,
        content=content,
        document_name=document_name,
        summary_type=summary_type,
        difficulty=difficulty,
    )
    pdf_filename = build_summary_pdf_filename(document_name)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{pdf_filename}"'},
    )


# ----------------------------------------------------------------------
# Quiz Endpoints
# ----------------------------------------------------------------------
async def api_generate_quiz(request: Request) -> JSONResponse:
    services = _get_services(request)
    quota_err = _enforce_quota(services, "quizzes")
    if quota_err is not None:
        return quota_err
    body = await _parse_json(request)
    doc_id = str(body.get("document_id", "")).strip()
    user_prompt = str(body.get("user_prompt", "")).strip()
    raw_global = str(body.get("global_difficulty", "")).strip()
    global_diff = (
        infer_difficulty_from_prompt(user_prompt)
        if not raw_global or raw_global == "Auto" or user_prompt
        else raw_global
    )
    quiz_diff = str(body.get("quiz_difficulty", "Medium")).strip()
    try:
        num_q = max(1, min(30, int(body.get("num_questions", 5) or 5)))
    except (TypeError, ValueError):
        return JSONResponse({"error": "Invalid question count."}, status_code=400)

    if not doc_id:
        return JSONResponse({"error": "Please select a study note."}, status_code=400)

    try:
        quiz_data = await run_in_threadpool(
            services.quiz_service.generate_quiz,
            document_id=doc_id,
            quiz_difficulty=quiz_diff,
            global_difficulty=global_diff,
            num_questions=num_q,
            user_prompt=user_prompt,
        )
        quiz_data["adapted_difficulty"] = global_diff
        return JSONResponse(quiz_data)
    except (QuizServiceError, GeminiConfigurationError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"Quiz generation failed: {exc}"}, status_code=500)


async def api_retake_quiz(request: Request) -> JSONResponse:
    services = _get_services(request)
    body = await _parse_json(request)
    source_quiz = body.get("source_quiz")
    questions_subset = body.get("questions_subset")
    label = str(body.get("label", "Retake")).strip() or "Retake"

    if not isinstance(source_quiz, dict) or not isinstance(questions_subset, list) or not questions_subset:
        return JSONResponse({"error": "No questions available for retake."}, status_code=400)
    src_doc_id = str(source_quiz.get("document_id") or "").strip()
    if not src_doc_id or not services.db.get_document_by_id(src_doc_id):
        return JSONResponse({"error": "Source document was not found in your workspace."}, status_code=404)

    try:
        retake = services.quiz_service.create_retake_quiz(
            source_quiz=source_quiz,
            questions_subset=questions_subset,
            label=label,
        )
        return JSONResponse(retake)
    except QuizServiceError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_submit_quiz(request: Request) -> JSONResponse:
    services = _get_services(request)
    ws_id = get_current_workspace_id()
    idem_key = (request.headers.get("idempotency-key") or "").strip()[:120]
    idem_cache_key = f"idem:{ws_id}:quiz_submit:{idem_key}" if idem_key else ""
    if idem_cache_key:
        cached = _cache.get_json(idem_cache_key)
        if cached is not None:
            return JSONResponse(cached, headers={"X-Idempotent-Replay": "true"})

    body = await _parse_json(request)
    quiz_id = str(body.get("quiz_id", "")).strip()
    questions = body.get("questions") or []
    raw_answers = body.get("user_answers") or {}

    if not quiz_id or not isinstance(questions, list) or not questions:
        return JSONResponse({"error": "Invalid quiz submission payload."}, status_code=400)

    try:
        user_answers = {int(k): str(v) for k, v in raw_answers.items()}
    except (TypeError, ValueError, AttributeError):
        return JSONResponse({"error": "Invalid answer mapping in quiz submission."}, status_code=400)
    try:
        result = services.quiz_service.grade_and_save_quiz(
            quiz_id=quiz_id,
            questions=questions,
            user_answers=user_answers,
        )
        _invalidate_workspace_cache(ws_id)
        if idem_cache_key:
            _cache.set_json(idem_cache_key, result, ttl=300)
        return JSONResponse(result)
    except QuizServiceError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


# ----------------------------------------------------------------------
# AI Tutor (RAG) Endpoints
# ----------------------------------------------------------------------
async def api_tutor_history(request: Request) -> JSONResponse:
    services = _get_services(request)
    session_id = request.query_params.get("session_id", "default_session")
    try:
        limit = max(1, min(200, int(request.query_params.get("limit", "50"))))
    except (TypeError, ValueError):
        limit = 50
    history = services.db.get_chat_history(session_id=session_id, limit=limit)
    return JSONResponse({"history": history})


async def api_tutor_clear(request: Request) -> JSONResponse:
    services = _get_services(request)
    session_id = request.query_params.get("session_id")
    deleted = services.db.clear_chat_history(session_id=session_id or None)
    return JSONResponse({"cleared": deleted})


async def api_tutor_ask(request: Request) -> JSONResponse:
    services = _get_services(request)
    quota_err = _enforce_quota(services, "tutor")
    if quota_err is not None:
        return quota_err
    body = await _parse_json(request)
    question = str(body.get("question", "")).strip()
    session_id = str(body.get("session_id", "default_session")).strip() or "default_session"
    difficulty = infer_difficulty_from_prompt(question)
    document_id = body.get("document_id") or None

    if not question:
        return JSONResponse({"error": "Please enter a question."}, status_code=400)

    try:
        mem_context = build_memory_prompt_block(services.db)
        try:
            observe_user_message(services.db, question)
        except Exception:
            pass
        result = await run_in_threadpool(
            services.rag_service.ask_tutor,
            question=question,
            session_id=session_id,
            difficulty=difficulty,
            document_id=document_id,
            include_examples=True,
            allow_general_context=True,
            top_k=None,
            memory_context=mem_context,
        )
        return JSONResponse(result)
    except (RAGServiceError, GeminiConfigurationError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"error": f"AI Tutor could not answer right now: {exc}"}, status_code=500)


# ----------------------------------------------------------------------
# Flashcards & Focus Studio Endpoints
# ----------------------------------------------------------------------
async def api_generate_flashcards(request: Request) -> JSONResponse:
    services = _get_services(request)
    body = await _parse_json(request)
    doc_id = str(body.get("document_id", "")).strip()
    deck_mode = str(body.get("deck_mode", "Concept Q&A")).strip()
    try:
        card_count = max(1, min(20, int(body.get("card_count", 8) or 8)))
    except (TypeError, ValueError):
        card_count = 8
    user_prompt = str(body.get("user_prompt", "")).strip()
    raw_diff = str(body.get("difficulty", "")).strip()
    difficulty = (
        infer_difficulty_from_prompt(user_prompt)
        if not raw_diff or raw_diff == "Auto" or user_prompt
        else raw_diff
    )

    if not doc_id:
        return JSONResponse({"error": "Please select a study note."}, status_code=400)

    doc = services.db.get_document_by_id(doc_id)
    if not doc:
        return JSONResponse({"error": "Selected document was not found."}, status_code=404)

    filename = doc["filename"]
    chunks = services.chroma_service.get_document_chunks(doc_id)
    if not chunks:
        return JSONResponse({"error": "No text chunks found for this note."}, status_code=400)

    fallback_used = False
    warning_msg = ""
    cards: list[dict[str, str]] = []

    if services.gemini_service.is_configured():
        try:
            notes_excerpt = services.document_service.get_document_content(doc_id, max_chars=12000)
            focus_extra = f" Extra instruction from student: {user_prompt}." if user_prompt else ""
            lang_rule = build_multilingual_prompt_rule(user_prompt, notes_excerpt)
            prompt = (
                f"Create exactly {card_count} high-yield study flashcards from '{filename}' "
                f"focused on '{deck_mode}' for a {difficulty} level learner.{focus_extra}\n"
                f"{lang_rule}\n"
                "Return ONLY a JSON array of objects, each with keys: "
                "'front' (concise question or prompt), 'back' (clear answer), and 'topic' (short 1-3 word tag).\n\n"
                f"Study Notes:\n{notes_excerpt}"
            )
            raw = await run_in_threadpool(services.gemini_service.generate_json, prompt, 0.25)
            payload = extract_json_payload(raw) if isinstance(raw, str) else raw
            if isinstance(payload, dict):
                payload = payload.get("flashcards") or payload.get("cards") or []
            cards = [
                {
                    "front": str(item.get("front", "")).strip(),
                    "back": str(item.get("back", "")).strip(),
                    "topic": str(item.get("topic", "Core Concept")).strip() or "Core Concept",
                }
                for item in (payload if isinstance(payload, list) else [])
                if isinstance(item, dict) and item.get("front") and item.get("back")
            ]
        except Exception as exc:
            fallback_used = True
            warning_msg = f"Used note-derived flashcards (AI fallback: {exc})"
    else:
        fallback_used = True
        warning_msg = "Gemini API key not configured — showing note-derived flashcards."

    if not cards:
        cards = _build_chunk_flashcards(chunks, filename, limit=card_count)

    return JSONResponse(
        {
            "document_id": doc_id,
            "filename": filename,
            "cards": cards,
            "adapted_difficulty": difficulty,
            "fallback": fallback_used,
            "warning": warning_msg,
        }
    )


async def api_generate_cheatsheet(request: Request) -> JSONResponse:
    services = _get_services(request)
    body = await _parse_json(request)
    doc_id = str(body.get("document_id", "")).strip()
    user_prompt = str(body.get("user_prompt", "")).strip()
    raw_diff = str(body.get("difficulty", "")).strip()
    difficulty = (
        infer_difficulty_from_prompt(user_prompt)
        if not raw_diff or raw_diff == "Auto" or user_prompt
        else raw_diff
    )

    if not doc_id:
        return JSONResponse({"error": "Please select a study note."}, status_code=400)

    doc = services.db.get_document_by_id(doc_id)
    if not doc:
        return JSONResponse({"error": "Selected document was not found."}, status_code=404)

    if not services.gemini_service.is_configured():
        return JSONResponse(
            {"error": "No AI provider is active yet. Open 'Connect Free AI' to link a free key (Gemini, Groq, OpenRouter, Mistral, or Hugging Face) or configure an inbuilt server key."},
            status_code=400,
        )

    try:
        content = services.document_service.get_document_content(doc_id, max_chars=14000)
        extra_req = f" Student prompt focus: {user_prompt}." if user_prompt else ""
        lang_rule = build_multilingual_prompt_rule(user_prompt, content)
        prompt = (
            f"Create a compact, high-yield 1-page exam cheat sheet from '{doc['filename']}' "
            f"for a {difficulty} student.{extra_req}\n{lang_rule}\n"
            "Include: 1) Core Formulas/Rules, 2) Must-Know Terms, "
            "3) Common Exam Traps. Use clean markdown bullets.\n\n"
            f"Notes:\n{content}"
        )
        sheet = await run_in_threadpool(services.gemini_service.generate_text, prompt, 0.2)
        return JSONResponse(
            {
                "document_id": doc_id,
                "filename": doc["filename"],
                "adapted_difficulty": difficulty,
                "content": sheet,
            }
        )
    except Exception as exc:
        return JSONResponse({"error": f"Could not extract cheat sheet: {exc}"}, status_code=500)


# ----------------------------------------------------------------------
# Performance & Settings Endpoints
# ----------------------------------------------------------------------
async def api_performance(request: Request) -> JSONResponse:
    services = _get_services(request)
    data = services.analytics_service.get_performance_analytics()
    data["chunk_count"] = services.chroma_service.count_chunks()
    raw_limit = request.query_params.get("limit")
    raw_offset = request.query_params.get("offset", "0")
    try:
        offset = max(0, int(raw_offset))
    except (TypeError, ValueError):
        offset = 0
    if raw_limit is not None:
        try:
            limit = max(1, min(100, int(raw_limit)))
        except (TypeError, ValueError):
            limit = 20
        total_attempts = services.db.count_quiz_results()
        paged = services.db.list_quiz_results(limit=limit, offset=offset)
        data["attempts"] = paged
        data["pagination"] = {
            "total": total_attempts,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + len(paged)) < total_attempts,
        }
    return JSONResponse(data)


async def api_performance_detail(request: Request) -> JSONResponse:
    services = _get_services(request)
    result_id = request.path_params["result_id"]
    details = services.db.get_quiz_result_details(result_id)
    if not details:
        return JSONResponse({"error": "Quiz result not found."}, status_code=404)
    return JSONResponse(details)


async def api_save_settings(request: Request) -> JSONResponse:
    services = _get_services(request)
    body = await _parse_json(request)
    db = services.db

    if "default_difficulty" in body and body["default_difficulty"] in GLOBAL_DIFFICULTIES:
        db.set_setting("default_difficulty", str(body["default_difficulty"]))

    if "theme" in body and body["theme"] in ("Light", "Dark"):
        db.set_setting("theme", str(body["theme"]))

    if "ui_scale" in body and body["ui_scale"] in ("compact", "normal", "large"):
        db.set_setting("ui_scale", str(body["ui_scale"]))

    if "preferred_language" in body:
        cand = str(body["preferred_language"] or "en").strip().lower()
        if cand in ALLOWED_UI_LANGS:
            db.set_setting("preferred_language", cand)

    return JSONResponse({"preferences": _read_preferences(services)})


async def api_test_gemini(request: Request) -> JSONResponse:
    services = _get_services(request)
    ok, msg = await run_in_threadpool(services.gemini_service.test_connection)
    raw_status = services.gemini_service.active_status() if hasattr(services.gemini_service, "active_status") else None
    status = raw_status if isinstance(raw_status, dict) else {"configured": bool(ok)}
    return JSONResponse({"ok": ok, "message": msg, "ai_status": status}, status_code=200 if ok else 400)


async def api_account_profile(request: Request) -> JSONResponse:
    """Return or update the signed-in Firebase user's profile and auto-issued SDA Access ID."""
    user = get_current_user()
    if user is None:
        return JSONResponse({"error": "Please sign in first to manage your SDA account."}, status_code=401)
    services = _get_services(request)
    if request.method == "POST":
        body = await _parse_json(request)
        pref = str(body.get("preferred_ai_provider") or "").strip().lower()
        if pref and pref not in AI_PROVIDERS:
            pref = "auto"
        account = _get_or_create_account_payload(
            services,
            display_name=str(body.get("display_name") or ""),
            email=str(body.get("email") or ""),
            phone_number=str(body.get("phone_number") or ""),
            preferred_ai_provider=pref or None,
        )
        return JSONResponse({"account": account, "preferences": _read_preferences(services)})
    return JSONResponse({"account": _get_or_create_account_payload(services), "preferences": _read_preferences(services)})


async def api_account_rotate_access_id(request: Request) -> JSONResponse:
    """Rotate the signed-in user's personal SDA Access ID."""
    user = get_current_user()
    if user is None:
        return JSONResponse({"error": "Please sign in first to rotate your SDA Access ID."}, status_code=401)
    services = _get_services(request)
    # Ensure account exists before rotating
    _get_or_create_account_payload(services)
    row = services.db.rotate_sda_access_id(user.uid)
    if not row:
        return JSONResponse({"error": "Account not found."}, status_code=404)
    return JSONResponse(
        {
            "account": {
                "uid": row["uid"],
                "sda_access_id": row["sda_access_id"],
                "display_name": row["display_name"],
                "email": row["email"],
                "phone_number": row["phone_number"],
                "picture": user.picture,
                "provider": row["provider"],
                "preferred_ai_provider": row["preferred_ai_provider"],
                "created_at": row["created_at"],
            }
        }
    )


async def api_tts_voice(request: Request) -> Response:
    """Synthesize spoken WAV audio via Gemini TTS or Sarvam AI (Hindi, Gujarati, English)."""
    services = _get_services(request)
    body = await _parse_json(request)
    text = str(body.get("text", "")).strip()
    language = str(body.get("language", "")).strip() or None
    if not text:
        return JSONResponse({"error": "No text provided for voice synthesis."}, status_code=400)

    gemini_key = (request.headers.get("x-gemini-tts-key") or "").strip()
    if not gemini_key:
        req_provider = (request.headers.get("x-ai-provider") or "").strip().lower()
        req_key = (
            request.headers.get("x-ai-api-key")
            or request.headers.get("x-gemini-api-key")
            or ""
        ).strip()
        if req_key and (req_provider in ("", "gemini", "auto") or req_key.startswith(("AIza", "AQ."))):
            gemini_key = req_key
    if not gemini_key:
        gemini_key = get_gemini_api_key()

    try:
        try:
            result = await run_in_threadpool(
                services.voice_service.synthesize_wav, text, language, gemini_key or None
            )
        except TypeError:
            result = await run_in_threadpool(services.voice_service.synthesize_wav, text, language)
        if isinstance(result, tuple):
            wav_bytes, lang_code, provider = result
        else:
            wav_bytes, lang_code, provider = result, (language or "en-IN"), "sapi"
        return Response(
            content=wav_bytes,
            media_type="audio/wav",
            headers={
                "X-Voice-Language": lang_code,
                "X-Voice-Provider": provider,
            },
        )
    except VoiceServiceError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


def _warm_runtime_services(app_instance: Starlette) -> None:
    """Warm up ChromaDB and embedding weights in background so first PDF upload is fast."""
    try:
        svc = app_instance.state.services
        if svc is None:
            svc = build_services()
            app_instance.state.services = svc
        svc.chroma_service.warmup()
        svc.embedding_service.warmup()
    except Exception:
        pass


@asynccontextmanager
async def _app_lifespan(app_instance: Starlette):
    # Skip expensive ML model warmup when tests inject custom mocked services
    if app_instance.state.services is None:
        threading.Thread(
            target=_warm_runtime_services,
            args=(app_instance,),
            daemon=True,
        ).start()
    yield


_WORKSPACE_COOKIE = "sb_workspace_id"
_WORKSPACE_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class _RequestGeminiKeyMiddleware(BaseHTTPMiddleware):
    """Scope workspace by verified Firebase UID (or guest cookie) and bind per-request AI config."""

    async def dispatch(self, request: Request, call_next):
        verified_user = None
        auth_header = (request.headers.get("authorization") or "").strip()
        if auth_header.lower().startswith("bearer "):
            raw_token = auth_header[7:].strip()
            if raw_token:
                verified_user = await run_in_threadpool(verify_firebase_id_token, raw_token)

        raw_ws = (request.cookies.get(_WORKSPACE_COOKIE) or "").strip()
        is_new_ws = not bool(_WORKSPACE_ID_RE.match(raw_ws))
        guest_ws_id = secrets.token_hex(16) if is_new_ws else raw_ws
        ws_id = workspace_id_for_uid(verified_user.uid) if verified_user else guest_ws_id

        # Multi-platform per-request AI headers (legacy X-Gemini-Api-Key still supported)
        raw_provider = (request.headers.get("x-ai-provider") or "").strip().lower()
        raw_model = (request.headers.get("x-ai-model") or "").strip()
        raw_ai_key = (request.headers.get("x-ai-api-key") or "").strip()
        raw_legacy_key = (request.headers.get("x-gemini-api-key") or "").strip()

        chosen_key = ""
        chosen_provider = raw_provider if raw_provider in AI_PROVIDERS else ""
        if raw_ai_key and validate_api_key_format(raw_ai_key):
            chosen_key = raw_ai_key
            if not chosen_provider or chosen_provider == "auto":
                chosen_provider = "gemini"
        elif raw_legacy_key and validate_api_key_format(raw_legacy_key):
            chosen_key = raw_legacy_key
            chosen_provider = "gemini"

        with request_user(verified_user), request_workspace(ws_id):
            if chosen_key or chosen_provider or raw_model:
                with request_ai_config(provider=chosen_provider, api_key=chosen_key, model=raw_model):
                    response = await call_next(request)
            else:
                response = await call_next(request)

        if is_new_ws and request.url.path not in ("/favicon.ico", "/manifest.json", "/sw.js", "/robots.txt", "/sitemap.xml", "/googlea34499d893ddd3c4.html", "/.well-known/assetlinks.json", "/download/apk", "/app-auth", "/healthz", "/readyz") and not request.url.path.startswith("/static/"):
            proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
            is_https = proto.split(",")[0].strip() == "https"
            response.set_cookie(
                key=_WORKSPACE_COOKIE,
                value=guest_ws_id,
                max_age=365 * 24 * 60 * 60,
                path="/",
                httponly=True,
                samesite="lax",
                secure=is_https,
            )
        return response


_COMPRESSIBLE_PREFIXES = ("text/", "application/json", "application/javascript", "application/manifest+json", "application/xml")
_EXPENSIVE_API_PATHS = {
    "/api/documents/upload",
    "/api/summary",
    "/api/summary/pdf",
    "/api/quiz/generate",
    "/api/tutor/ask",
    "/api/discover",
    "/api/schedules/generate",
    "/api/flashcards/generate",
    "/api/focus/cheatsheet",
    "/api/voice",
}


class _ObservabilityAndSecurityMiddleware(BaseHTTPMiddleware):
    """Add structured JSON logging, W3C tracing, rate limiting, security headers & Brotli/Gzip compression."""

    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        req_id = (request.headers.get("x-request-id") or secrets.token_hex(8)).strip()[:64]
        trace_id, span_id, traceparent = parse_or_create_traceparent(request.headers.get("traceparent"))
        path = request.url.path

        # Sliding-window rate limiting on /api/*
        rl_remaining: int | None = None
        if path.startswith("/api/"):
            client_ip = (
                (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
                or (request.client.host if request.client else "unknown")
            )
            is_expensive = path in _EXPENSIVE_API_PATHS
            bucket = f"{'ai' if is_expensive else 'gen'}:{hash_identifier(client_ip)}"
            limit = _RATE_LIMIT_AI if is_expensive else _RATE_LIMIT_GENERAL
            allowed, retry_after, rl_remaining = _rate_limiter.check(bucket, limit, _RATE_LIMIT_WINDOW_SEC)
            if not allowed:
                return JSONResponse(
                    {"error": "Too many requests. Please slow down and try again shortly."},
                    status_code=429,
                    headers={
                        "Retry-After": str(retry_after),
                        "X-RateLimit-Limit": str(limit),
                        "X-RateLimit-Remaining": "0",
                        "X-Request-ID": req_id,
                        "traceparent": traceparent,
                    },
                )

        response = await call_next(request)

        # Compress eligible text/JSON responses (Brotli if installed, else stdlib gzip)
        accept_enc = (request.headers.get("accept-encoding") or "").lower()
        content_type = (response.headers.get("content-type") or "").lower()
        already_encoded = bool(response.headers.get("content-encoding"))
        wants_br = _brotli is not None and "br" in accept_enc
        wants_gzip = "gzip" in accept_enc
        is_compressible = (
            not already_encoded
            and (wants_br or wants_gzip)
            and any(content_type.startswith(p) for p in _COMPRESSIBLE_PREFIXES)
            and hasattr(response, "body_iterator")
            and path != "/download/apk"
        )
        if is_compressible:
            chunks = [chunk async for chunk in response.body_iterator]
            raw_body = b"".join(chunks)
            if len(raw_body) >= 512:
                if wants_br:
                    compressed = _brotli.compress(raw_body, quality=4)
                    enc = "br"
                else:
                    compressed = gzip.compress(raw_body, compresslevel=5)
                    enc = "gzip"
                if len(compressed) < len(raw_body):
                    headers = {
                        k: v for k, v in response.headers.items()
                        if k.lower() not in ("content-length", "content-encoding")
                    }
                    headers["Content-Encoding"] = enc
                    headers["Vary"] = "Accept-Encoding"
                    response = Response(
                        content=compressed,
                        status_code=response.status_code,
                        headers=headers,
                        media_type=response.media_type,
                    )
                else:
                    response = Response(
                        content=raw_body,
                        status_code=response.status_code,
                        headers=dict(response.headers),
                        media_type=response.media_type,
                    )
            else:
                response = Response(
                    content=raw_body,
                    status_code=response.status_code,
                    headers=dict(response.headers),
                    media_type=response.media_type,
                )

        # Security, tracing & cache headers
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower().split(",")[0].strip()
        if proto == "https":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-Request-ID"] = req_id
        response.headers["traceparent"] = traceparent
        if rl_remaining is not None:
            response.headers["X-RateLimit-Remaining"] = str(rl_remaining)

        if path not in ("/healthz", "/readyz"):
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            _logger.info(
                "http_request",
                extra={
                    "structured_fields": {
                        "request_id": req_id,
                        "trace_id": trace_id,
                        "span_id": span_id,
                        "method": request.method,
                        "path": path,
                        "status": response.status_code,
                        "latency_ms": latency_ms,
                    }
                },
            )
        return response


async def healthz(request: Request) -> JSONResponse:
    """Fast liveness probe for Cloud Run / Kubernetes / Nginx."""
    return JSONResponse({"status": "ok", "version": APP_VERSION})


async def readyz(request: Request) -> JSONResponse:
    """Readiness probe verifying SQLite connectivity."""
    try:
        services = _get_services(request)
        with services.db.get_connection() as conn:
            conn.execute("SELECT 1").fetchone()
        return JSONResponse({"status": "ready", "cache_backend": _cache.backend})
    except Exception as exc:
        return JSONResponse({"status": "unavailable", "error": str(exc)}, status_code=503)


async def api_job_status(request: Request) -> JSONResponse:
    """Poll status of a background job scoped to the caller's workspace."""
    job_id = str(request.path_params.get("job_id") or "")
    rec = _job_queue.get(job_id, get_current_workspace_id())
    if not rec:
        return JSONResponse({"error": "Job not found."}, status_code=404)
    return JSONResponse({"job": rec})


async def api_admin_metrics(request: Request) -> JSONResponse:
    """RBAC-protected operational metrics endpoint (admin role required)."""
    user = get_current_user()
    if user is None:
        return JSONResponse({"error": "Authentication required."}, status_code=401)
    if not has_role(user, "admin"):
        return JSONResponse({"error": "Forbidden: admin role required."}, status_code=403)
    services = _get_services(request)
    ai_breakers: dict[str, Any] = {}
    raw_breakers = getattr(services.gemini_service, "_circuit_breakers", None)
    if isinstance(raw_breakers, dict):
        for name, br in raw_breakers.items():
            status = br.status() if hasattr(br, "status") else None
            if isinstance(status, dict):
                ai_breakers[name] = status
    tts_br = getattr(services.voice_service, "_gemini_tts_breaker", None)
    if tts_br is not None and hasattr(tts_br, "status"):
        tts_status = tts_br.status()
        if isinstance(tts_status, dict):
            ai_breakers["tts:gemini"] = tts_status
    return JSONResponse({
        "version": APP_VERSION,
        "cache_backend": _cache.backend,
        "jobs": _job_queue.stats(),
        "circuit_breakers": ai_breakers,
        "brotli_available": _brotli is not None,
    })


async def api_admin_backup(request: Request) -> JSONResponse:
    """RBAC-protected online SQLite backup using sqlite3 Connection.backup()."""
    user = get_current_user()
    if user is None:
        return JSONResponse({"error": "Authentication required."}, status_code=401)
    if not has_role(user, "admin"):
        return JSONResponse({"error": "Forbidden: admin role required."}, status_code=403)
    services = _get_services(request)
    backup_dir = BASE_DIR / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    dest = backup_dir / f"sda_backup_{ts}.db"

    def _run_backup() -> dict[str, Any]:
        with services.db.get_connection() as src_conn:
            with sqlite3.connect(str(dest)) as dst_conn:
                src_conn.backup(dst_conn)
        return {"backup_file": dest.name, "size_bytes": dest.stat().st_size}

    info = await run_in_threadpool(_run_backup)
    return JSONResponse({"ok": True, **info})


async def api_memories_list(request: Request) -> JSONResponse:
    services = _get_services(request)
    items = services.db.list_memories(active_only=False, limit=150)
    auto_pref = str(services.db.get_setting("auto_memory_enabled", "1")).strip().lower()
    auto_enabled = auto_pref not in ("0", "false", "off", "no")
    return JSONResponse({
        "memories": items,
        "total": len(items),
        "active_count": sum(1 for m in items if m.get("is_active")),
        "auto_memory_enabled": auto_enabled,
        "preferred_language": str(services.db.get_setting("preferred_language", "en") or "en").strip().lower(),
        "recommended_languages": get_recommended_languages(services.db, limit=4),
    })


async def api_memories_create(request: Request) -> JSONResponse:
    services = _get_services(request)
    body = await _parse_json(request)
    content = str(body.get("content") or "").strip()
    if not content:
        return JSONResponse({"error": "Please enter a memory note."}, status_code=400)
    category = str(body.get("category") or "behavior").strip().lower()
    title = str(body.get("title") or "").strip()
    created = services.db.add_memory(content=content, category=category, title=title, source="manual")
    return JSONResponse({"memory": created}, status_code=201)


async def api_memories_update(request: Request) -> JSONResponse:
    services = _get_services(request)
    memory_id = str(request.path_params.get("memory_id") or "")
    body = await _parse_json(request)
    updated = services.db.update_memory(
        memory_id,
        content=body.get("content") if "content" in body else None,
        category=body.get("category") if "category" in body else None,
        title=body.get("title") if "title" in body else None,
        is_active=body.get("is_active") if "is_active" in body else None,
    )
    if not updated:
        return JSONResponse({"error": "Memory not found."}, status_code=404)
    return JSONResponse({"memory": updated})


async def api_memories_delete(request: Request) -> JSONResponse:
    services = _get_services(request)
    memory_id = str(request.path_params.get("memory_id") or "")
    deleted = services.db.delete_memory(memory_id)
    if not deleted:
        return JSONResponse({"error": "Memory not found."}, status_code=404)
    return JSONResponse({"deleted": True, "id": memory_id})


async def api_memories_clear(request: Request) -> JSONResponse:
    services = _get_services(request)
    count = services.db.clear_memories()
    return JSONResponse({"cleared": count})


async def api_memories_settings(request: Request) -> JSONResponse:
    services = _get_services(request)
    body = await _parse_json(request)
    enabled = bool(body.get("auto_memory_enabled", True))
    services.db.set_setting("auto_memory_enabled", "1" if enabled else "0")
    return JSONResponse({"auto_memory_enabled": enabled})


async def api_discover(request: Request) -> JSONResponse:
    """Google-style web, scholar, and note discovery paired with AI Overview & chat."""
    services = _get_services(request)
    body = await _parse_json(request)
    query = str(body.get("query") or "").strip()
    mode = str(body.get("mode") or "all").strip().lower()
    history = body.get("history") if isinstance(body.get("history"), list) else []
    if not query:
        return JSONResponse({"error": "Please enter a search query or question."}, status_code=400)
    disc_svc = services.discovery_service or DiscoveryService(
        gemini_service=services.gemini_service,
        rag_service=services.rag_service,
    )
    quota_err = _enforce_quota(services, "discover")
    if quota_err is not None:
        return quota_err
    mem_context = build_memory_prompt_block(services.db)
    auto_saved: list[dict[str, Any]] = []
    try:
        auto_saved = observe_user_message(services.db, query)
    except Exception:
        pass
    result = await run_in_threadpool(
        lambda: disc_svc.discover(
            query=query,
            mode=mode,
            history=history,
            memory_context=mem_context,
        )
    )
    if auto_saved:
        result["memories_learned"] = len(auto_saved)
    return JSONResponse(result)


async def api_discover_suggest(request: Request) -> JSONResponse:
    """Autocomplete suggestions for the Discovery search bar (cached 5 minutes)."""
    q = str(request.query_params.get("q") or "").strip()[:120]
    if len(q) < 2:
        return JSONResponse({"query": q, "suggestions": []})
    cache_key = f"discover_suggest:{q.lower()}"
    cached = _cache.get_json(cache_key)
    if cached is not None:
        return JSONResponse(cached, headers={"X-Cache": "HIT"})
    services = _get_services(request)
    disc_svc = services.discovery_service or DiscoveryService(
        gemini_service=services.gemini_service,
        rag_service=services.rag_service,
    )
    suggestions = await run_in_threadpool(disc_svc.suggest, q, 6)
    payload = {"query": q, "suggestions": suggestions}
    _cache.set_json(cache_key, payload, ttl=300)
    return JSONResponse(payload, headers={"X-Cache": "MISS"})


async def api_discover_threads_list(request: Request) -> JSONResponse:
    services = _get_services(request)
    threads = services.db.list_discover_threads(limit=20)
    return JSONResponse({"threads": threads, "workspace_id": get_current_workspace_id()})


async def api_discover_threads_save(request: Request) -> JSONResponse:
    services = _get_services(request)
    body = await _parse_json(request)
    title = str(body.get("title") or "").strip()
    if not title:
        return JSONResponse({"error": "Thread title is required."}, status_code=400)
    thread = services.db.save_discover_thread(
        title=title,
        mode=str(body.get("mode") or "all"),
        messages=body.get("messages") if isinstance(body.get("messages"), list) else [],
        source_count=int(body.get("source_count") or 0),
        thread_id=str(body.get("id") or "").strip() or None,
    )
    return JSONResponse({"thread": thread}, status_code=201)


async def api_discover_threads_delete(request: Request) -> JSONResponse:
    services = _get_services(request)
    tid = str(request.path_params.get("thread_id") or "")
    deleted = services.db.delete_discover_thread(tid)
    if not deleted:
        return JSONResponse({"error": "Thread not found."}, status_code=404)
    return JSONResponse({"deleted": True, "id": tid})


async def api_discover_threads_clear(request: Request) -> JSONResponse:
    services = _get_services(request)
    cleared = services.db.clear_discover_threads()
    return JSONResponse({"cleared": cleared})


async def api_schedules_list(request: Request) -> JSONResponse:
    services = _get_services(request)
    items = services.db.list_study_schedules(limit=12)
    active = next((s for s in items if s.get("is_active")), items[0] if items else None)
    return JSONResponse({"schedules": items, "active": active, "workspace_id": get_current_workspace_id()})


async def api_schedules_generate(request: Request) -> JSONResponse:
    from services.schedule_service import generate_three_schedules

    services = _get_services(request)
    quota_err = _enforce_quota(services, "schedules")
    if quota_err is not None:
        return quota_err
    body = await _parse_json(request)
    profile, options, source = await run_in_threadpool(generate_three_schedules, services.gemini_service, body)
    return JSONResponse({"profile": profile, "options": options, "source": source})


async def api_schedules_save(request: Request) -> JSONResponse:
    from services.schedule_service import _clean_blocks

    services = _get_services(request)
    body = await _parse_json(request)
    blocks = _clean_blocks(body.get("blocks"))
    if not blocks:
        return JSONResponse({"error": "Schedule must include at least one time block."}, status_code=400)
    sched = services.db.save_study_schedule(
        title=str(body.get("title") or "My Study Schedule"),
        strategy=str(body.get("strategy") or ""),
        profile=body.get("profile") if isinstance(body.get("profile"), dict) else {},
        blocks=blocks,
        is_active=bool(body.get("is_active", True)),
        reminders_enabled=bool(body.get("reminders_enabled", True)),
        reminder_lead_min=int(body.get("reminder_lead_min") if body.get("reminder_lead_min") is not None else 5),
    )
    return JSONResponse({"schedule": sched}, status_code=201)


async def api_schedules_update(request: Request) -> JSONResponse:
    services = _get_services(request)
    sid = str(request.path_params.get("schedule_id") or "")
    body = await _parse_json(request)
    updated = services.db.update_study_schedule(
        sid,
        is_active=body.get("is_active") if "is_active" in body else None,
        reminders_enabled=body.get("reminders_enabled") if "reminders_enabled" in body else None,
        reminder_lead_min=body.get("reminder_lead_min") if "reminder_lead_min" in body else None,
    )
    if not updated:
        return JSONResponse({"error": "Schedule not found."}, status_code=404)
    return JSONResponse({"schedule": updated})


async def api_schedules_delete(request: Request) -> JSONResponse:
    services = _get_services(request)
    sid = str(request.path_params.get("schedule_id") or "")
    if not services.db.delete_study_schedule(sid):
        return JSONResponse({"error": "Schedule not found."}, status_code=404)
    return JSONResponse({"deleted": True, "id": sid})


def create_app(services: ServiceContainer | None = None) -> Starlette:
    """Create the Starlette ASGI application."""
    routes = [
        Route("/", index_page, methods=["GET"]),
        Route("/index.html", index_page, methods=["GET"]),
        Route("/study.html", index_page, methods=["GET"]),
        Route("/discover", discover_page, methods=["GET"]),
        Route("/discover.html", discover_page, methods=["GET"]),
        Route("/privacy", privacy_page, methods=["GET"]),
        Route("/privacy-policy", privacy_page, methods=["GET"]),
        Route("/terms", terms_page, methods=["GET"]),
        Route("/terms-of-service", terms_page, methods=["GET"]),
        Route("/refund", refund_page, methods=["GET"]),
        Route("/refund-policy", refund_page, methods=["GET"]),
        Route("/contact", contact_page, methods=["GET"]),
        Route("/about", contact_page, methods=["GET"]),
        Route("/pricing", pricing_page, methods=["GET"]),
        Route("/api/plan", api_plan_status, methods=["GET"]),
        Route("/api/admin/set-plan", api_admin_set_plan, methods=["POST"]),
        Route("/healthz", healthz, methods=["GET"]),
        Route("/readyz", readyz, methods=["GET"]),
        Route("/favicon.ico", favicon_empty, methods=["GET"]),
        Route("/manifest.json", manifest_json, methods=["GET"]),
        Route("/sw.js", service_worker_js, methods=["GET"]),
        Route("/robots.txt", robots_txt, methods=["GET"]),
        Route("/sitemap.xml", sitemap_xml, methods=["GET"]),
        Route("/googlea34499d893ddd3c4.html", google_site_verification, methods=["GET"]),
        Route("/.well-known/assetlinks.json", assetlinks_json, methods=["GET"]),
        Route("/download/apk", download_android_apk, methods=["GET"]),
        Route("/app-auth", app_auth_page, methods=["GET"]),
        Route("/static/{filename}", static_asset, methods=["GET"]),
        Route("/api/bootstrap", api_bootstrap, methods=["GET"]),
        Route("/api/dashboard", api_dashboard, methods=["GET"]),
        Route("/api/account/profile", api_account_profile, methods=["GET", "POST"]),
        Route("/api/account/rotate-access-id", api_account_rotate_access_id, methods=["POST"]),
        Route("/api/documents", api_list_documents, methods=["GET"]),
        Route("/api/documents/upload", api_upload_documents, methods=["POST"]),
        Route("/api/documents/{doc_id}/chunks", api_document_chunks, methods=["GET"]),
        Route("/api/documents/{doc_id}", api_delete_document, methods=["DELETE"]),
        Route("/api/summary", api_generate_summary, methods=["POST"]),
        Route("/api/summary/pdf", api_export_summary_pdf, methods=["POST"]),
        Route("/api/quiz/generate", api_generate_quiz, methods=["POST"]),
        Route("/api/quiz/retake", api_retake_quiz, methods=["POST"]),
        Route("/api/quiz/submit", api_submit_quiz, methods=["POST"]),
        Route("/api/tutor/history", api_tutor_history, methods=["GET"]),
        Route("/api/tutor/history", api_tutor_clear, methods=["DELETE"]),
        Route("/api/tutor/ask", api_tutor_ask, methods=["POST"]),
        Route("/api/memories", api_memories_list, methods=["GET"]),
        Route("/api/memories", api_memories_create, methods=["POST"]),
        Route("/api/memories", api_memories_clear, methods=["DELETE"]),
        Route("/api/memories/settings", api_memories_settings, methods=["POST"]),
        Route("/api/memories/{memory_id}", api_memories_update, methods=["PATCH"]),
        Route("/api/memories/{memory_id}", api_memories_delete, methods=["DELETE"]),
        Route("/api/discover", api_discover, methods=["POST"]),
        Route("/api/discover/suggest", api_discover_suggest, methods=["GET"]),
        Route("/api/discover/threads", api_discover_threads_list, methods=["GET"]),
        Route("/api/discover/threads", api_discover_threads_save, methods=["POST"]),
        Route("/api/discover/threads", api_discover_threads_clear, methods=["DELETE"]),
        Route("/api/discover/threads/{thread_id}", api_discover_threads_delete, methods=["DELETE"]),
        Route("/api/schedules", api_schedules_list, methods=["GET"]),
        Route("/api/schedules/generate", api_schedules_generate, methods=["POST"]),
        Route("/api/schedules", api_schedules_save, methods=["POST"]),
        Route("/api/schedules/{schedule_id}", api_schedules_update, methods=["PATCH"]),
        Route("/api/schedules/{schedule_id}", api_schedules_delete, methods=["DELETE"]),
        Route("/api/flashcards/generate", api_generate_flashcards, methods=["POST"]),
        Route("/api/focus/cheatsheet", api_generate_cheatsheet, methods=["POST"]),
        Route("/api/performance", api_performance, methods=["GET"]),
        Route("/api/performance/{result_id}", api_performance_detail, methods=["GET"]),
        Route("/api/settings", api_save_settings, methods=["POST"]),
        Route("/api/settings/test-gemini", api_test_gemini, methods=["POST"]),
        Route("/api/ai/test", api_test_gemini, methods=["POST"]),
        Route("/api/voice", api_tts_voice, methods=["POST"]),
        Route("/api/jobs/{job_id}", api_job_status, methods=["GET"]),
        Route("/api/admin/metrics", api_admin_metrics, methods=["GET"]),
        Route("/api/admin/backup", api_admin_backup, methods=["POST"]),
    ]
    application = Starlette(
        routes=routes,
        middleware=[
            Middleware(_ObservabilityAndSecurityMiddleware),
            Middleware(_RequestGeminiKeyMiddleware),
        ],
        lifespan=_app_lifespan,
    )
    application.state.services = services
    return application


app = create_app()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app:app", host="127.0.0.1", port=port, reload=False)
