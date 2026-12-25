"""Text-to-speech synthesis service powered by Gemini TTS and Sarvam AI with SAPI fallback."""

from __future__ import annotations

import base64
import io
import re
import subprocess
import sys
import wave

import httpx

from config import SARVAM_TTS_MODEL, SARVAM_TTS_SPEAKER, get_sarvam_api_key

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
GEMINI_TTS_MODEL = "gemini-2.5-flash-preview-tts"
GEMINI_TTS_VOICE = "Kore"
GEMINI_TTS_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_TTS_MODEL}:generateContent"

_SUPPORTED_TTS_LANGS = {
    "en-IN",
    "hi-IN",
    "gu-IN",
    "mr-IN",
    "bn-IN",
    "ta-IN",
    "te-IN",
    "kn-IN",
    "ml-IN",
    "pa-IN",
    "od-IN",
}

_SCRIPT_LANG_MAP = (
    (0x0A80, 0x0AFF, "gu-IN"),  # Gujarati
    (0x0900, 0x097F, "hi-IN"),  # Devanagari (Hindi)
    (0x0980, 0x09FF, "bn-IN"),  # Bengali
    (0x0A00, 0x0A7F, "pa-IN"),  # Gurmukhi (Punjabi)
    (0x0B80, 0x0BFF, "ta-IN"),  # Tamil
    (0x0C00, 0x0C7F, "te-IN"),  # Telugu
    (0x0C80, 0x0CFF, "kn-IN"),  # Kannada
    (0x0D00, 0x0D7F, "ml-IN"),  # Malayalam
    (0x0B00, 0x0B7F, "od-IN"),  # Odia
)

_PS_TTS_SCRIPT = r"""
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$text = [Console]::In.ReadToEnd().Trim()
if ([string]::IsNullOrWhiteSpace($text)) {
    throw "Empty speech text."
}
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
    """Detect BCP-47 language tag (hi-IN, gu-IN, en-IN, etc.) from text."""
    sample = (text or "")[:3000]
    counts: dict[str, int] = {}
    for ch in sample:
        code = ord(ch)
        if code < 0x0900:
            continue
        for lo, hi, tag in _SCRIPT_LANG_MAP:
            if lo <= code <= hi:
                counts[tag] = counts.get(tag, 0) + 1
                break
    if counts:
        top_tag, top_count = max(counts.items(), key=lambda kv: kv[1])
        if top_count >= 2:
            if top_tag == "hi-IN" and explicit_lang == "mr-IN":
                return "mr-IN"
            return top_tag

    cleaned_explicit = (explicit_lang or "").strip()
    if cleaned_explicit in _SUPPORTED_TTS_LANGS:
        return cleaned_explicit
    return "en-IN"


class VoiceServiceError(Exception):
    """Raised when text-to-speech synthesis fails."""


class VoiceService:
    """Synthesizes spoken WAV audio via Gemini TTS or Sarvam AI with Windows SAPI fallback."""

    MAX_CHARS = 2400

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
        voice_name: str = GEMINI_TTS_VOICE,
    ) -> bytes:
        from services.reliability import CircuitBreaker

        breaker = getattr(self, "_gemini_tts_breaker", None)
        if breaker is None:
            breaker = CircuitBreaker(name="tts:gemini", failure_threshold=4, recovery_seconds=30.0)
            self._gemini_tts_breaker = breaker
        if not breaker.allow_request():
            raise VoiceServiceError("Gemini TTS is temporarily paused after repeated errors. Falling back to device voice.")

        payload = {
            "contents": [{"parts": [{"text": text}]}],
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
            resp = httpx.post(
                GEMINI_TTS_URL,
                headers={
                    "x-goog-api-key": gemini_api_key.strip(),
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=35.0,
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
        payload = {
            "text": text,
            "target_language_code": language_code,
            "speaker": speaker,
            "model": model,
        }
        try:
            resp = httpx.post(
                SARVAM_TTS_URL,
                headers={
                    "api-subscription-key": key,
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=30.0,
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
                "Connect a Gemini API key in Free AI (or set SARVAM_API_KEY in .env) for voice synthesis."
            )
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    _PS_TTS_SCRIPT,
                ],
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
        """Synthesize spoken WAV audio and return (wav_bytes, language_code, provider)."""
        clean = " ".join((text or "").split()).strip()
        if not clean:
            raise VoiceServiceError("No text provided for voice synthesis.")

        trimmed = clean[: self.MAX_CHARS]
        lang_code = detect_tts_language_code(trimmed, explicit_lang=language)

        cleaned_gemini_key = (gemini_api_key or "").strip()
        if cleaned_gemini_key:
            try:
                wav_bytes = self._synthesize_with_gemini(trimmed, cleaned_gemini_key)
                return wav_bytes, lang_code, "gemini"
            except VoiceServiceError:
                if self.api_key:
                    wav_bytes = self._synthesize_with_sarvam(trimmed, lang_code)
                    return wav_bytes, lang_code, "sarvam"
                raise

        if self.api_key:
            wav_bytes = self._synthesize_with_sarvam(trimmed, lang_code)
            return wav_bytes, lang_code, "sarvam"

        if lang_code != "en-IN":
            raise VoiceServiceError(
                f"Connect a Gemini API key in Free AI (or set SARVAM_API_KEY in .env) for {lang_code} voice."
            )
        return self._synthesize_with_windows_sapi(trimmed), lang_code, "sapi"
