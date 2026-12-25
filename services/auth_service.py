"""Firebase ID token verification & public config helpers (zero heavy SDK bloat)."""

from __future__ import annotations

import base64
import contextvars
import hashlib
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import httpx
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding

from config import BASE_DIR

FIREBASE_CONFIG_PATH = BASE_DIR / "firebase-applet-config.json"
_CERTS_URL = "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"

_certs_lock = threading.Lock()
_cached_certs: dict[str, str] = {}
_certs_expires_at: float = 0.0

_request_user_var: contextvars.ContextVar["VerifiedFirebaseUser | None"] = contextvars.ContextVar(
    "request_firebase_user", default=None
)


@dataclass(frozen=True)
class VerifiedFirebaseUser:
    """Verified identity claims extracted from a Firebase Auth ID token."""

    uid: str
    email: str = ""
    phone_number: str = ""
    name: str = ""
    picture: str = ""
    sign_in_provider: str = "google"
    role: str = "student"


def resolve_role_for_email(email: str) -> str:
    """Assign 'admin' only to explicitly configured ADMIN_EMAILS; everyone else is 'student'."""
    raw = os.getenv("ADMIN_EMAILS", "")
    admins = {e.strip().lower() for e in raw.split(",") if e.strip()}
    if email and email.strip().lower() in admins:
        return "admin"
    return "student"


def has_role(user: VerifiedFirebaseUser | None, required_role: str) -> bool:
    """RBAC guard supporting hierarchical roles: student < admin."""
    if user is None:
        return False
    ranks = {"guest": 0, "student": 1, "instructor": 2, "admin": 3}
    return ranks.get(user.role.lower(), 0) >= ranks.get(required_role.lower(), 99)


def get_current_user() -> VerifiedFirebaseUser | None:
    return _request_user_var.get()


@contextmanager
def request_user(user: VerifiedFirebaseUser | None) -> Iterator[None]:
    token = _request_user_var.set(user)
    try:
        yield
    finally:
        _request_user_var.reset(token)


def workspace_id_for_uid(uid: str) -> str:
    """Map a Firebase UID deterministically to a 32-char isolated workspace ID."""
    digest = hashlib.sha256(f"sda-user:{uid}".encode("utf-8")).hexdigest()
    return f"u_{digest[:30]}"


def load_firebase_client_config(path: Path = FIREBASE_CONFIG_PATH) -> dict[str, str]:
    """Return public Firebase Web SDK configuration (safe to expose to browsers)."""
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("apiKey") and raw.get("projectId"):
                return {
                    "apiKey": str(raw.get("apiKey", "")),
                    "authDomain": str(raw.get("authDomain", "")),
                    "projectId": str(raw.get("projectId", "")),
                    "storageBucket": str(raw.get("storageBucket", "")),
                    "messagingSenderId": str(raw.get("messagingSenderId", "")),
                    "appId": str(raw.get("appId", "")),
                }
        except Exception:
            pass
    return {}


def get_firebase_project_id() -> str:
    cfg = load_firebase_client_config()
    return (os.getenv("FIREBASE_PROJECT_ID") or cfg.get("projectId") or "").strip()


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def _fetch_google_certs(force: bool = False) -> dict[str, str]:
    global _cached_certs, _certs_expires_at
    now = time.time()
    with _certs_lock:
        if not force and _cached_certs and now < _certs_expires_at:
            return _cached_certs
        resp = httpx.get(_CERTS_URL, timeout=8.0)
        resp.raise_for_status()
        certs = resp.json()
        if not isinstance(certs, dict) or not certs:
            raise ValueError("Invalid Google x509 certificate response.")
        max_age = 3600
        cc = resp.headers.get("cache-control", "")
        m = re.search(r"max-age=(\d+)", cc)
        if m:
            max_age = max(60, min(86400, int(m.group(1))))
        _cached_certs = {str(k): str(v) for k, v in certs.items()}
        _certs_expires_at = now + max_age
        return _cached_certs


def verify_firebase_id_token(
    id_token: str,
    *,
    project_id: str | None = None,
    certs_override: dict[str, str] | None = None,
) -> VerifiedFirebaseUser | None:
    """Verify RS256 signature and core claims of a Firebase Auth ID token."""
    token = (id_token or "").strip()
    if not token:
        return None
    target_project = (project_id or get_firebase_project_id()).strip()
    if not target_project:
        return None

    parts = token.split(".")
    if len(parts) != 3:
        return None
    header_b64, payload_b64, sig_b64 = parts

    try:
        header = json.loads(_b64url_decode(header_b64))
        payload = json.loads(_b64url_decode(payload_b64))
        signature = _b64url_decode(sig_b64)
    except Exception:
        return None

    if not isinstance(header, dict) or not isinstance(payload, dict):
        return None
    if header.get("alg") != "RS256":
        return None
    kid = str(header.get("kid") or "").strip()
    if not kid:
        return None

    try:
        certs = certs_override if certs_override is not None else _fetch_google_certs(False)
        pem = certs.get(kid)
        if not pem and certs_override is None:
            certs = _fetch_google_certs(True)
            pem = certs.get(kid)
        if not pem:
            return None
        cert = x509.load_pem_x509_certificate(pem.encode("utf-8"))
        signed_input = f"{header_b64}.{payload_b64}".encode("ascii")
        cert.public_key().verify(signature, signed_input, padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, Exception):
        return None

    now = time.time()
    exp = float(payload.get("exp") or 0)
    iat = float(payload.get("iat") or 0)
    auth_time = float(payload.get("auth_time") or 0)
    aud = str(payload.get("aud") or "")
    iss = str(payload.get("iss") or "")
    uid = str(payload.get("sub") or "").strip()

    if not uid or len(uid) > 128:
        return None
    if aud != target_project:
        return None
    if iss != f"https://securetoken.google.com/{target_project}":
        return None
    if exp <= now - 30:
        return None
    if iat > now + 300:
        return None
    if auth_time and auth_time > now + 300:
        return None

    fb_claims: dict[str, Any] = payload.get("firebase") if isinstance(payload.get("firebase"), dict) else {}
    provider = str(fb_claims.get("sign_in_provider") or "google")
    if provider == "google.com":
        provider = "google"
    elif provider == "password":
        provider = "email"
    elif provider == "phone":
        provider = "phone"

    email = str(payload.get("email") or "").strip()
    return VerifiedFirebaseUser(
        uid=uid,
        email=email,
        phone_number=str(payload.get("phone_number") or "").strip(),
        name=str(payload.get("name") or "").strip(),
        picture=str(payload.get("picture") or "").strip(),
        sign_in_provider=provider,
        role=resolve_role_for_email(email),
    )
