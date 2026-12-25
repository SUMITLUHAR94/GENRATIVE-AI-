"""Fast world-language text-to-speech service powered by Gemini TTS, Sarvam AI, and SAPI fallback.

Performance optimizations:
- Reusable keep-alive httpx.Client pool (skips repeated TLS handshakes)
- Bounded thread-safe LRU audio cache for instant (<20ms) replay
- Automatic detection across major world scripts (Indic, Arabic, CJK, Cyrillic, Greek, Hebrew, Thai, Latin)
- Lower-latency chunked synthesis friendly to parallel client prefetching
"""

from __future__ import annotations

import base64
import hashlib
import io
import re
import subprocess
import sys
import threading
import wave
from collections import OrderedDict

import httpx

from config import SARVAM_TTS_MODEL, SARVAM_TTS_SPEAKER, get_sarvam_api_key

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"
GEMINI_TTS_VOICE = "Kore"
GEMINI_TTS_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_TTS_MODEL}:generateContent"

_SUPPORTED_TTS_LANGS = {
    # Indic languages
    "en-IN", "hi-IN", "gu-IN", "mr-IN", "bn-IN", "ta-IN",
    "te-IN", "kn-IN", "ml-IN", "pa-IN", "od-IN", "ne-NP", "si-LK", "ur-PK",
    # Major world languages
    "en-US", "en-GB", "es-ES", "fr-FR", "de-DE", "pt-BR", "it-IT",
    "ru-RU", "uk-UA", "zh-CN", "ja-JP", "ko-KR", "ar-SA", "fa-IR",
    "tr-TR", "vi-VN", "id-ID", "ms-MY", "th-TH", "nl-NL", "pl-PL",
    "sv-SE", "el-GR", "he-IL", "sw-KE",
}

_SARVAM_LANGS = {
    "en-IN", "hi-IN", "gu-IN", "mr-IN", "bn-IN", "ta-IN",
    "te-IN", "kn-IN", "ml-IN", "pa-IN", "od-IN",
}

_SCRIPT_LANG_MAP = (
    (0x0A80, 0x0AFF, "gu-IN"),  # Gujarati
    (0x0900, 0x097F, "hi-IN"),  # Devanagari (Hindi / Marathi / Nepali)
    (0x0980, 0x09FF, "bn-IN"),  # Bengali
    (0x0A00, 0x0A7F, "pa-IN"),  # Gurmukhi (Punjabi)
    (0x0B00, 0x0B7F, "od-IN"),  # Odia
    (0x0B80, 0x0BFF, "ta-IN"),  # Tamil
    (0x0C00, 0x0C7F, "te-IN"),  # Telugu
    (0x0C80, 0x0CFF, "kn-IN"),  # Kannada
    (0x0D00, 0x0D7F, "ml-IN"),  # Malayalam
    (0x0D80, 0x0DFF, "si-LK"),  # Sinhala
    (0x0600, 0x06FF, "ar-SA"),  # Arabic / Urdu / Persian
    (0x0590, 0x05FF, "he-IL"),  # Hebrew
    (0x0400, 0x04FF, "ru-RU"),  # Cyrillic (Russian / Ukrainian)
    (0x0370, 0x03FF, "el-GR"),  # Greek
    (0x0E00, 0x0E7F, "th-TH"),  # Thai
    (0x3040, 0x30FF, "ja-JP"),  # Japanese Hiragana / Katakana
    (0xAC00, 0xD7AF, "ko-KR"),  # Korean Hangul
    (0x4E00, 0x9FFF, "zh-CN"),  # Chinese Han
)

_LANG_NAMES = {
    "gu-IN": "Gujarati", "hi-IN": "Hindi", "mr-IN": "Marathi", "bn-IN": "Bengali",
    "pa-IN": "Punjabi", "od-IN": "Odia", "ta-IN": "Tamil", "te-IN": "Telugu",
    "kn-IN": "Kannada", "ml-IN": "Malayalam", "ne-NP": "Nepali", "si-LK": "Sinhala",
    "ur-PK": "Urdu", "ar-SA": "Arabic", "fa-IR": "Persian", "he-IL": "Hebrew",
    "ru-RU": "Russian", "uk-UA": "Ukrainian", "el-GR": "Greek", "th-TH": "Thai",
    "ja-JP": "Japanese", "ko-KR": "Korean", "zh-CN": "Chinese", "es-ES": "Spanish",
    "fr-FR": "French", "de-DE": "German", "pt-BR": "Portuguese", "it-IT": "Italian",
    "tr-TR": "Turkish", "vi-VN": "Vietnamese", "id-ID": "Indonesian", "ms-MY": "Malay",
    "en-IN": "English", "en-US": "English", "en-GB": "English",
}

_PS_TTS_SCRIPT = r"""
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$text = [Console]::In.ReadToEnd().Trim()
if ([string]::IsNullOrWhiteSpace($text)) { throw "Empty speech text." }
Add-Type -AssemblyName System.Speech
$ms = New-Object System.IO.MemoryStream
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $synth.Rate = 0
    $synth.SetOutputToWaveStream($ms)
    $synth.Speak($text)
    [Console]::Out.Write([Convert]::ToBase64String($ms.ToArray()))
} finally {
    $synth.Dispose()
    $ms.Dispose()
}
""".strip()

# Shared keep-alive HTTP client for fast repeat TTS requests
_ORIG_HTTPX_POST = httpx.post
_HTTP_CLIENT_LOCK = threading.Lock()
_SHARED_HTTP_CLIENT: httpx.Client | None = None

# Bounded in-memory LRU cache for synthesized WAV audio
_AUDIO_CACHE_LOCK = threading.Lock()
_AUDIO_CACHE: OrderedDict[str, tuple[bytes, str, str]] = OrderedDict()
_AUDIO_CACHE_MAX = 96


def _get_http_client() -> httpx.Client:
    global _SHARED_HTTP_CLIENT
    with _HTTP_CLIENT_LOCK:
        if _SHARED_HTTP_CLIENT is None or _SHARED_HTTP_CLIENT.is_closed:
            _SHARED_HTTP_CLIENT = httpx.Client(
                timeout=httpx.Timeout(connect=4.0, read=18.0, write=8.0, pool=4.0),
                limits=httpx.Limits(max_connections=12, max_keepalive_connections=6),
            )
        return _SHARED_HTTP_CLIENT


def _post_json(url: str, *, headers: dict[str, str], json: dict[str, object]) -> httpx.Response:
    if httpx.post is not _ORIG_HTTPX_POST:
        return httpx.post(url, headers=headers, json=json, timeout=18.0)
    return _get_http_client().post(url, headers=headers, json=json)


def _cache_key(text: str, lang_code: str, provider_scope: str) -> str:
    h = hashlib.sha256(f"{provider_scope}|{lang_code}|{text}".encode("utf-8")).hexdigest()
    return h[:32]


def _get_cached_audio(key: str) -> tuple[bytes, str, str] | None:
    with _AUDIO_CACHE_LOCK:
        entry = _AUDIO_CACHE.get(key)
        if entry is not None:
            _AUDIO_CACHE.move_to_end(key)
        return entry


def _set_cached_audio(key: str, value: tuple[bytes, str, str]) -> None:
    # Avoid caching huge clips (> 1.5 MB) to keep RAM footprint tiny
    if len(value[0]) > 1_500_000:
        return
    with _AUDIO_CACHE_LOCK:
        _AUDIO_CACHE[key] = value
        _AUDIO_CACHE.move_to_end(key)
        while len(_AUDIO_CACHE) > _AUDIO_CACHE_MAX:
            _AUDIO_CACHE.popitem(last=False)


def pcm_to_wav_bytes(
    pcm_bytes: bytes,
    sample_rate: int = 24000,
    channels: int = 1,
    sample_width: int = 2,
) -> bytes:
    """Wrap raw 16-bit signed PCM audio into a playable RIFF/WAVE container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def detect_tts_language_code(text: str, explicit_lang: str | None = None) -> str:
    """Detect BCP-47 language tag across major world scripts and languages."""
    sample = (text or "")[:3000]
    counts: dict[str, int] = {}
    for ch in sample:
        code = ord(ch)
        if code < 0x0370:
            continue
        for lo, hi, tag in _SCRIPT_LANG_MAP:
            if lo <= code <= hi:
                counts[tag] = counts.get(tag, 0) + 1
                break
    if counts:
        top_tag, top_count = max(counts.items(), key=lambda kv: kv[1])
        if top_count >= 2:
            if top_tag == "hi-IN" and explicit_lang in ("mr-IN", "ne-NP"):
                return explicit_lang
            if top_tag == "ar-SA" and explicit_lang in ("ur-PK", "fa-IR"):
                return explicit_lang
            if top_tag == "ru-RU" and explicit_lang == "uk-UA":
                return "uk-UA"
            return top_tag

    cleaned_explicit = (explicit_lang or "").strip()
    if cleaned_explicit in _SUPPORTED_TTS_LANGS:
        return cleaned_explicit
    # Accept valid short/BCP-47 tags like "es", "fr-FR", "pt-PT" gracefully
    if re.match(r"^[a-z]{2}(-[A-Z]{2})?$", cleaned_explicit):
        return cleaned_explicit
    return "en-IN"


class VoiceServiceError(Exception):
    """Raised when text-to-speech synthesis fails."""


class VoiceService:
    """Synthesizes spoken WAV audio in world languages via Gemini TTS or Sarvam AI."""

    MAX_CHARS = 1800

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str | None = None,
        speaker: str | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._explicit_model = model_name
        self._explicit_speaker = speaker

    @property
    def api_key(self) -> str:
        return get_sarvam_api_key(self._explicit_api_key)

    def is_sarvam_configured(self) -> bool:
        return bool(self.api_key)

    def _synthesize_with_gemini(
        self,
        text: str,
        gemini_api_key: str,
        language_code: str = "en-IN",
        voice_name: str = GEMINI_TTS_VOICE,
    ) -> bytes:
        from services.reliability import CircuitBreaker

        breaker = getattr(self, "_gemini_tts_breaker", None)
        if breaker is None:
            breaker = CircuitBreaker(name="tts:gemini", failure_threshold=4, recovery_seconds=30.0)
            self._gemini_tts_breaker = breaker
        if not breaker.allow_request():
            raise VoiceServiceError("Gemini TTS is temporarily paused after repeated errors. Using device voice.")

        lang_name = _LANG_NAMES.get(language_code, "")
        prompt_text = f"Read aloud naturally in {lang_name}: {text}" if lang_name and not language_code.startswith("en") else text

        payload = {
            "contents": [{"parts": [{"text": prompt_text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": voice_name,
                        }
                    }
                },
            },
        }
        try:
            resp = _post_json(
                GEMINI_TTS_URL,
                headers={
                    "x-goog-api-key": gemini_api_key.strip(),
                    "Content-Type": "application/json",
                },
                json=payload,
            )
        except Exception as exc:
            breaker.record_failure()
            raise VoiceServiceError(f"Gemini TTS request failed: {exc}") from exc

        if resp.status_code >= 400:
            if resp.status_code in (429, 502, 503, 504):
                breaker.record_failure()
            detail = resp.text.strip()[:260]
            raise VoiceServiceError(f"Gemini TTS error ({resp.status_code}): {detail}")

        breaker.record_success()
        try:
            data = resp.json()
            parts = data["candidates"][0]["content"]["parts"]
            inline = next((p["inlineData"] for p in parts if "inlineData" in p), None)
            if not inline or not inline.get("data"):
                raise ValueError("Missing inline audio data in Gemini response.")
            raw_bytes = base64.b64decode(inline["data"])
            mime_type = str(inline.get("mimeType") or "").lower()
        except Exception as exc:
            raise VoiceServiceError(f"Invalid Gemini TTS audio payload: {exc}") from exc

        if not raw_bytes:
            raise VoiceServiceError("Gemini TTS returned empty audio.")
        if "wav" in mime_type or raw_bytes.startswith(b"RIFF"):
            return raw_bytes

        sample_rate = 24000
        rate_match = re.search(r"rate=(\d+)", mime_type)
        if rate_match:
            try:
                parsed = int(rate_match.group(1))
                if 8000 <= parsed <= 48000:
                    sample_rate = parsed
            except ValueError:
                pass
        return pcm_to_wav_bytes(raw_bytes, sample_rate=sample_rate)

    def _synthesize_with_sarvam(self, text: str, language_code: str) -> bytes:
        key = self.api_key
        model = (self._explicit_model or SARVAM_TTS_MODEL or "bulbul:v3").strip()
        speaker = (self._explicit_speaker or SARVAM_TTS_SPEAKER or "shubh").strip()
        sarvam_lang = language_code if language_code in _SARVAM_LANGS else "en-IN"
        payload = {
            "text": text,
            "target_language_code": sarvam_lang,
            "speaker": speaker,
            "model": model,
        }
        try:
            resp = _post_json(
                SARVAM_TTS_URL,
                headers={
                    "api-subscription-key": key,
                    "Content-Type": "application/json",
                },
                json=payload,
            )
        except Exception as exc:
            raise VoiceServiceError(f"Sarvam AI TTS request failed: {exc}") from exc

        if resp.status_code >= 400:
            detail = resp.text.strip()[:300]
            raise VoiceServiceError(f"Sarvam AI TTS error ({resp.status_code}): {detail}")

        try:
            data = resp.json()
            audios = data.get("audios") or []
            if not audios:
                raise ValueError("Missing 'audios' array in response.")
            audio_bytes = base64.b64decode(audios[0])
        except Exception as exc:
            raise VoiceServiceError(f"Invalid Sarvam AI TTS audio payload: {exc}") from exc

        if not audio_bytes:
            raise VoiceServiceError("Sarvam AI returned empty audio.")
        return audio_bytes

    def _synthesize_with_windows_sapi(self, text: str) -> bytes:
        if sys.platform != "win32":
            raise VoiceServiceError(
                "Connect a Gemini API key in Free AI (or set SARVAM_API_KEY in .env) for high-quality world-language voice."
            )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_TTS_SCRIPT],
                input=text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=25,
                check=False,
            )
        except Exception as exc:
            raise VoiceServiceError(f"Voice engine invocation failed: {exc}") from exc

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "Unknown speech error").strip()
            raise VoiceServiceError(f"Voice synthesis failed: {err}")

        raw_b64 = (proc.stdout or "").strip()
        if not raw_b64:
            raise VoiceServiceError("Voice engine returned empty audio.")
        try:
            wav_bytes = base64.b64decode(raw_b64)
        except Exception as exc:
            raise VoiceServiceError(f"Invalid audio payload: {exc}") from exc
        if not wav_bytes.startswith(b"RIFF"):
            raise VoiceServiceError("Voice engine returned non-WAV audio data.")
        return wav_bytes

    def synthesize_wav(
        self,
        text: str,
        language: str | None = None,
        gemini_api_key: str | None = None,
    ) -> tuple[bytes, str, str]:
        """Synthesize spoken WAV audio with LRU caching and return (wav_bytes, language_code, provider)."""
        clean = " ".join((text or "").split()).strip()
        if not clean:
            raise VoiceServiceError("No text provided for voice synthesis.")

        trimmed = clean[: self.MAX_CHARS]
        lang_code = detect_tts_language_code(trimmed, explicit_lang=language)

        cleaned_gemini_key = (gemini_api_key or "").strip()
        provider_scope = "gemini" if cleaned_gemini_key else ("sarvam" if self.api_key else "local")
        ck = _cache_key(trimmed, lang_code, provider_scope)
        cached = _get_cached_audio(ck)
        if cached is not None:
            return cached

        if cleaned_gemini_key:
            try:
                wav_bytes = self._synthesize_with_gemini(trimmed, cleaned_gemini_key, language_code=lang_code)
                result = (wav_bytes, lang_code, "gemini")
                _set_cached_audio(ck, result)
                return result
            except VoiceServiceError:
                if self.api_key and lang_code in _SARVAM_LANGS:
                    wav_bytes = self._synthesize_with_sarvam(trimmed, lang_code)
                    result = (wav_bytes, lang_code, "sarvam")
                    _set_cached_audio(ck, result)
                    return result
                raise

        if self.api_key and lang_code in _SARVAM_LANGS:
            wav_bytes = self._synthesize_with_sarvam(trimmed, lang_code)
            result = (wav_bytes, lang_code, "sarvam")
            _set_cached_audio(ck, result)
            return result

        if lang_code != "en-IN":
            raise VoiceServiceError(
                f"Connect a Gemini API key in Free AI (or set SARVAM_API_KEY in .env) for {lang_code} cloud voice (using device voice fallback)."
            )
        return self._synthesize_with_windows_sapi(trimmed), lang_code, "sapi"
