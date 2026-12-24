"""Google Gemini API wrapper using the official google-genai SDK."""

from __future__ import annotations

import contextvars
import threading
import time
from contextlib import contextmanager

from google import genai
from google.genai import types

from config import get_gemini_api_key, get_gemini_model

_request_gemini_key_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_gemini_api_key", default=""
)


@contextmanager
def request_gemini_key(api_key: str | None):
    """Temporarily bind a caller-supplied Gemini API key for the current request only."""
    cleaned = (api_key or "").strip()
    token = _request_gemini_key_var.set(cleaned)
    try:
        yield
    finally:
        _request_gemini_key_var.reset(token)


class GeminiConfigurationError(Exception):
    """Raised when the Gemini API key is missing or invalid."""


class GeminiAPIError(Exception):
    """Raised when a Gemini API request fails."""


class GeminiService:
    """Service encapsulating Google Gemini API calls via google-genai."""

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._explicit_model = model_name
        self._client_lock = threading.Lock()
        self._cached_key: str = ""
        self._cached_client: genai.Client | None = None

    @property
    def api_key(self) -> str:
        req_key = _request_gemini_key_var.get()
        if req_key:
            return req_key
        return get_gemini_api_key(self._explicit_api_key)

    @property
    def model_name(self) -> str:
        return get_gemini_model(self._explicit_model)

    def is_configured(self) -> bool:
        """Return True if a non-placeholder API key is available."""
        return bool(self.api_key)

    def _get_client(self) -> genai.Client:
        req_key = _request_gemini_key_var.get()
        if req_key:
            # Never cache caller-supplied keys on the shared service instance
            return genai.Client(api_key=req_key)
        key = self.api_key
        if not key:
            raise GeminiConfigurationError(
                "Gemini API key is not configured. Add your key in Settings (saved only in your browser) or set GEMINI_API_KEY in .env."
            )
        with self._client_lock:
            if self._cached_client is None or self._cached_key != key:
                self._cached_client = genai.Client(api_key=key)
                self._cached_key = key
            return self._cached_client

    @staticmethod
    def _is_transient_error(exc: Exception) -> bool:
        msg = str(exc).lower()
        return any(
            token in msg
            for token in ("503", "unavailable", "429", "resource_exhausted", "high demand", "overloaded")
        )

    def _generate_content(
        self,
        prompt: str,
        config: types.GenerateContentConfig,
        error_label: str,
        empty_message: str,
    ) -> str:
        """Call Gemini with short retry + lightweight fallback on transient demand spikes."""
        client = self._get_client()
        candidates: list[str] = [self.model_name, self.model_name]
        if self.model_name != "gemini-2.5-flash-lite":
            candidates.append("gemini-2.5-flash-lite")

        last_exc: Exception | None = None
        for attempt, model in enumerate(candidates):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=config,
                )
                text = getattr(response, "text", None)
                if not text or not text.strip():
                    raise GeminiAPIError(empty_message)
                return text.strip()
            except (GeminiConfigurationError, GeminiAPIError):
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < len(candidates) - 1 and self._is_transient_error(exc):
                    time.sleep(0.75 * (attempt + 1))
                    continue
                raise GeminiAPIError(f"{error_label}: {exc}") from exc
        raise GeminiAPIError(f"{error_label}: {last_exc}")

    def generate_text(self, prompt: str, temperature: float = 0.3) -> str:
        """Generate a Markdown/text response from Gemini."""
        return self._generate_content(
            prompt=prompt,
            config=types.GenerateContentConfig(temperature=temperature),
            error_label="Gemini text generation failed",
            empty_message="Gemini returned an empty response.",
        )

    def generate_json(self, prompt: str, temperature: float = 0.2) -> str:
        """Generate a structured JSON response from Gemini."""
        return self._generate_content(
            prompt=prompt,
            config=types.GenerateContentConfig(
                temperature=temperature,
                response_mime_type="application/json",
            ),
            error_label="Gemini JSON generation failed",
            empty_message="Gemini returned an empty JSON response.",
        )

    def test_connection(self) -> tuple[bool, str]:
        """Verify that the configured API key and model respond cleanly."""
        try:
            reply = self.generate_text("Reply with exactly: OK", temperature=0.0)
            return True, f"Connected successfully to {self.model_name} ({reply[:20]})."
        except Exception as exc:
            return False, str(exc)
