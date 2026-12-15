"""Google Gemini API wrapper using the official google-genai SDK."""

from __future__ import annotations

from google import genai
from google.genai import types

from config import get_gemini_api_key, get_gemini_model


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

    @property
    def api_key(self) -> str:
        return get_gemini_api_key(self._explicit_api_key)

    @property
    def model_name(self) -> str:
        return get_gemini_model(self._explicit_model)

    def is_configured(self) -> bool:
        """Return True if a non-placeholder API key is available."""
        return bool(self.api_key)

    def _get_client(self) -> genai.Client:
        key = self.api_key
        if not key:
            raise GeminiConfigurationError(
                "Gemini API key is not configured. Add GEMINI_API_KEY to your .env file."
            )
        return genai.Client(api_key=key)

    def generate_text(self, prompt: str, temperature: float = 0.3) -> str:
        """Generate a Markdown/text response from Gemini."""
        client = self._get_client()
        try:
            response = client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=temperature),
            )
            text = getattr(response, "text", None)
            if not text or not text.strip():
                raise GeminiAPIError("Gemini returned an empty response.")
            return text.strip()
        except GeminiConfigurationError:
            raise
        except GeminiAPIError:
            raise
        except Exception as exc:
            raise GeminiAPIError(f"Gemini text generation failed: {exc}") from exc

    def generate_json(self, prompt: str, temperature: float = 0.2) -> str:
        """Generate a structured JSON response from Gemini."""
        client = self._get_client()
        try:
            response = client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=temperature,
                    response_mime_type="application/json",
                ),
            )
            text = getattr(response, "text", None)
            if not text or not text.strip():
                raise GeminiAPIError("Gemini returned an empty JSON response.")
            return text.strip()
        except GeminiConfigurationError:
            raise
        except GeminiAPIError:
            raise
        except Exception as exc:
            raise GeminiAPIError(f"Gemini JSON generation failed: {exc}") from exc

    def test_connection(self) -> tuple[bool, str]:
        """Verify that the configured API key and model respond cleanly."""
        try:
            reply = self.generate_text("Reply with exactly: OK", temperature=0.0)
            return True, f"Connected successfully to {self.model_name} ({reply[:20]})."
        except Exception as exc:
            return False, str(exc)
