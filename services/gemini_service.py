"""Multi-platform AI service supporting Google Gemini and free OpenAI-compatible providers."""

from __future__ import annotations

import contextvars
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from google import genai
from google.genai import types

from config import (
    AI_PROVIDERS,
    get_gemini_api_key,
    get_gemini_model,
    get_inbuilt_ai_provider,
    get_provider_env_key,
)


@dataclass(frozen=True)
class RequestAIConfig:
    """Request-scoped AI provider selection (never cached globally)."""

    provider: str = ""
    api_key: str = ""
    model: str = ""


_request_ai_config_var: contextvars.ContextVar[RequestAIConfig] = contextvars.ContextVar(
    "request_ai_config", default=RequestAIConfig()
)


@contextmanager
def request_ai_config(
    provider: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
):
    """Temporarily bind a caller-supplied AI provider/key/model for the current request only."""
    prov = (provider or "").strip().lower()
    if prov and prov not in AI_PROVIDERS:
        prov = ""
    cfg = RequestAIConfig(
        provider=prov,
        api_key=(api_key or "").strip(),
        model=(model or "").strip(),
    )
    token = _request_ai_config_var.set(cfg)
    try:
        yield
    finally:
        _request_ai_config_var.reset(token)


@contextmanager
def request_gemini_key(api_key: str | None):
    """Backwards-compatible helper binding a per-request Gemini API key."""
    with request_ai_config(provider="gemini", api_key=api_key, model=""):
        yield


class GeminiConfigurationError(Exception):
    """Raised when no AI provider API key is configured for the active request."""


class GeminiAPIError(Exception):
    """Raised when an AI provider API request fails."""


class GeminiService:
    """Unified AI service supporting Gemini (native SDK) and free OpenAI-compatible platforms."""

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

    def _resolve_active(self) -> tuple[str, str, str, bool]:
        """Return (provider_id, api_key, model, is_request_override)."""
        req = _request_ai_config_var.get()

        # Explicit caller-supplied key for a specific provider (never cached)
        if req.api_key:
            prov = req.provider if req.provider and req.provider != "auto" else "gemini"
            meta = AI_PROVIDERS.get(prov, AI_PROVIDERS["gemini"])
            allowed_models = list(meta.get("models") or [])
            default_model = str(meta.get("default_model") or get_gemini_model())
            model = req.model if req.model and (not allowed_models or req.model in allowed_models) else default_model
            return prov, req.api_key, model, True

        # Explicit provider preference without caller key -> check server env key
        if req.provider and req.provider != "auto":
            env_key = get_provider_env_key(req.provider)
            if env_key:
                meta = AI_PROVIDERS[req.provider]
                default_model = str(meta.get("default_model") or get_gemini_model())
                if req.provider == "gemini":
                    default_model = get_gemini_model(self._explicit_model)
                model = req.model or default_model
                return req.provider, env_key, model, False

        # Explicit constructor override (used in unit tests)
        if self._explicit_api_key:
            return "gemini", self._explicit_api_key.strip(), get_gemini_model(self._explicit_model), False

        # Default: first configured server inbuilt key
        prov, env_key, default_model = get_inbuilt_ai_provider()
        if prov and env_key:
            return prov, env_key, (self._explicit_model or default_model), False

        return req.provider or "auto", "", get_gemini_model(self._explicit_model), False

    @property
    def api_key(self) -> str:
        _, key, _, _ = self._resolve_active()
        return key

    @property
    def model_name(self) -> str:
        _, _, model, _ = self._resolve_active()
        return model

    @property
    def active_provider(self) -> str:
        prov, _, _, _ = self._resolve_active()
        return prov

    def active_status(self) -> dict[str, Any]:
        prov, key, model, is_override = self._resolve_active()
        meta = AI_PROVIDERS.get(prov, AI_PROVIDERS["auto"])
        return {
            "configured": bool(key),
            "provider": prov,
            "provider_name": str(meta["short_name"]),
            "model": model,
            "source": "browser" if is_override else ("inbuilt" if key else "none"),
        }

    def is_configured(self) -> bool:
        """Return True if a non-placeholder API key is available for the active provider."""
        _, key, _, _ = self._resolve_active()
        return bool(key)

    def _get_gemini_client(self, key: str, is_override: bool) -> genai.Client:
        if is_override:
            # Never cache caller-supplied keys on the shared service instance
            return genai.Client(api_key=key)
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
            for token in ("503", "unavailable", "429", "resource_exhausted", "high demand", "overloaded", "timeout")
        )

    def _generate_gemini(
        self,
        key: str,
        model_name: str,
        is_override: bool,
        prompt: str,
        config: types.GenerateContentConfig,
        error_label: str,
        empty_message: str,
    ) -> str:
        client = self._get_gemini_client(key, is_override)
        candidates: list[str] = [model_name, model_name]
        if model_name != "gemini-2.5-flash-lite":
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

    def _generate_openai_compat(
        self,
        provider_id: str,
        key: str,
        model_name: str,
        prompt: str,
        temperature: float,
        json_mode: bool,
        error_label: str,
        empty_message: str,
    ) -> str:
        meta = AI_PROVIDERS[provider_id]
        base_url = str(meta["base_url"]).rstrip("/")
        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        if provider_id == "openrouter":
            headers["HTTP-Referer"] = "https://sda-kd.cloud.run"
            headers["X-Title"] = "SDA: Study & Discovery AI"

        sys_msg = (
            "Respond with valid raw JSON only (no markdown fences or extra prose)."
            if json_mode
            else "You are SDA: Study & Discovery AI, a clear and helpful study tutor."
        )
        payload: dict[str, Any] = {
            "model": model_name,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": prompt},
            ],
        }
        if json_mode and provider_id in ("groq", "mistral"):
            payload["response_format"] = {"type": "json_object"}

        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                resp = httpx.post(url, headers=headers, json=payload, timeout=45.0)
                if resp.status_code in (429, 502, 503, 504) and attempt == 0:
                    time.sleep(0.8)
                    continue
                if resp.status_code >= 400:
                    detail = resp.text[:300]
                    try:
                        err_json = resp.json()
                        if isinstance(err_json.get("error"), dict):
                            detail = str(err_json["error"].get("message") or detail)
                        elif isinstance(err_json.get("error"), str):
                            detail = err_json["error"]
                    except Exception:
                        pass
                    raise GeminiAPIError(f"{meta['short_name']} error ({resp.status_code}): {detail}")
                data = resp.json()
                choices = data.get("choices") or []
                content = (choices[0].get("message", {}).get("content") if choices else "") or ""
                if not str(content).strip():
                    raise GeminiAPIError(empty_message)
                return str(content).strip()
            except (GeminiConfigurationError, GeminiAPIError):
                raise
            except Exception as exc:
                last_exc = exc
                if attempt == 0 and self._is_transient_error(exc):
                    time.sleep(0.8)
                    continue
                raise GeminiAPIError(f"{error_label}: {exc}") from exc
        raise GeminiAPIError(f"{error_label}: {last_exc}")

    def _dispatch(
        self,
        prompt: str,
        temperature: float,
        json_mode: bool,
        error_label: str,
        empty_message: str,
    ) -> str:
        from services.reliability import CircuitBreaker

        prov, key, model, is_override = self._resolve_active()
        if not key:
            raise GeminiConfigurationError(
                "No AI provider is active yet. Open 'Connect Free AI' to link a free key (Gemini, Groq, OpenRouter, Mistral, or Hugging Face), or configure an inbuilt server key in .env / Secret Manager."
            )
        breakers = getattr(self, "_circuit_breakers", None)
        if breakers is None:
            breakers = {}
            self._circuit_breakers = breakers
        breaker = breakers.get(prov)
        if breaker is None:
            breaker = CircuitBreaker(name=f"ai:{prov}", failure_threshold=4, recovery_seconds=30.0)
            breakers[prov] = breaker
        if not breaker.allow_request():
            raise GeminiAPIError(
                f"{AI_PROVIDERS.get(prov, {}).get('short_name', prov)} is temporarily paused after repeated errors. Please retry shortly or switch Free AI providers."
            )
        meta = AI_PROVIDERS.get(prov, AI_PROVIDERS["gemini"])
        try:
            if meta.get("protocol") == "openai":
                out = self._generate_openai_compat(
                    provider_id=prov,
                    key=key,
                    model_name=model,
                    prompt=prompt,
                    temperature=temperature,
                    json_mode=json_mode,
                    error_label=error_label,
                    empty_message=empty_message,
                )
            else:
                cfg = (
                    types.GenerateContentConfig(temperature=temperature, response_mime_type="application/json")
                    if json_mode
                    else types.GenerateContentConfig(temperature=temperature)
                )
                out = self._generate_gemini(
                    key=key,
                    model_name=model,
                    is_override=is_override,
                    prompt=prompt,
                    config=cfg,
                    error_label=error_label,
                    empty_message=empty_message,
                )
            breaker.record_success()
            return out
        except GeminiAPIError as exc:
            if any(tok in str(exc).lower() for tok in ("429", "502", "503", "504", "timeout", "unavailable")):
                breaker.record_failure()
            raise

    def generate_text(self, prompt: str, temperature: float = 0.3) -> str:
        """Generate a Markdown/text response from the active AI provider."""
        return self._dispatch(
            prompt=prompt,
            temperature=temperature,
            json_mode=False,
            error_label="AI text generation failed",
            empty_message="The AI provider returned an empty response.",
        )

    def generate_json(self, prompt: str, temperature: float = 0.2) -> str:
        """Generate a structured JSON response from the active AI provider."""
        return self._dispatch(
            prompt=prompt,
            temperature=temperature,
            json_mode=True,
            error_label="AI JSON generation failed",
            empty_message="The AI provider returned an empty JSON response.",
        )

    def test_connection(self) -> tuple[bool, str]:
        """Verify that the active provider, API key, and model respond cleanly."""
        prov, key, model, _ = self._resolve_active()
        meta = AI_PROVIDERS.get(prov, AI_PROVIDERS["auto"])
        if not key:
            return (
                False,
                "No AI key configured yet. Paste a free key in 'Connect Free AI' or set a server key in .env / Secret Manager.",
            )
        try:
            reply = self.generate_text("Reply with exactly: OK", temperature=0.0)
            return True, f"Connected to {meta['short_name']} ({model}): {reply[:24]}"
        except Exception as exc:
            return False, str(exc)
