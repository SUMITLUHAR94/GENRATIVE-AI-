"""Application configuration for Study Buddy – AI EdTech Tutor."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
CHROMA_DIR = DATA_DIR / "chroma_db"
DB_PATH = DATA_DIR / "study_buddy.db"
ENV_PATH = BASE_DIR / ".env"

# Load project .env first, then also load parent workspace .env for any missing vars (e.g. api_key)
if ENV_PATH.exists():
    load_dotenv(dotenv_path=ENV_PATH, override=False)
if (BASE_DIR.parent / ".env").exists():
    load_dotenv(dotenv_path=BASE_DIR.parent / ".env", override=False)

# Ensure required data directories exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
CHROMA_DIR.mkdir(parents=True, exist_ok=True)

APP_TITLE = "SDA"
APP_SUBTITLE = "Study & Discovery AI"
APP_VERSION = "1.0.0"

# Gemini & Embedding configuration
DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
SARVAM_TTS_MODEL = os.getenv("SARVAM_TTS_MODEL", "bulbul:v3")
SARVAM_TTS_SPEAKER = os.getenv("SARVAM_TTS_SPEAKER", "shubh")
EMBEDDING_MODEL_NAME = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
CHROMA_COLLECTION_NAME = "study_buddy_notes"

# Upload & document processing limits
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}
MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "250"))
MAX_UPLOAD_SIZE_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024
CHUNK_SIZE = 900
CHUNK_OVERLAP = 150
TOP_K_RETRIEVAL = 5

# Difficulty & Quiz settings
GLOBAL_DIFFICULTIES = ["Beginner", "Intermediate", "Advanced"]
QUIZ_DIFFICULTIES = ["Easy", "Medium", "Hard"]
QUIZ_QUESTION_COUNTS = [5, 10, 15, 20]
PASS_SCORE_PERCENTAGE = 60.0

GLOBAL_TO_QUIZ_DIFFICULTY = {
    "Beginner": "Easy",
    "Intermediate": "Medium",
    "Advanced": "Hard",
}

SUMMARY_TYPES = [
    "Short Summary",
    "Medium Summary",
    "Detailed Summary",
    "Bullet Point Summary",
    "Exam-Oriented Summary",
]

NAV_PAGES = [
    "Dashboard",
    "Study Studio",
    "Upload Notes",
    "AI Summary",
    "Generate Quiz",
    "Ask AI Tutor",
    "Flashcards",
    "Focus Studio",
    "My Performance",
    "Settings",
]


def get_gemini_api_key(session_override: str | None = None) -> str:
    """Return the active Gemini API key from session state or environment."""
    if session_override and session_override.strip():
        return session_override.strip()

    for env_var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "api_key"):
        val = os.getenv(env_var, "").strip().strip('"').strip("'")
        if val and val not in {"your_api_key_here", "your_actual_gemini_api_key"}:
            return val
    return ""


def get_gemini_model(session_override: str | None = None) -> str:
    """Return the configured Gemini model name."""
    if session_override and session_override.strip():
        return session_override.strip()
    return os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL


def get_sarvam_api_key(session_override: str | None = None) -> str:
    """Return the configured Sarvam AI subscription key from override or environment."""
    if session_override and session_override.strip():
        return session_override.strip()

    val = os.getenv("SARVAM_API_KEY", "").strip().strip('"').strip("'")
    if val and val not in {"your_sarvam_api_key_here", "your_api_key_here"}:
        return val
    return ""


# Multi-platform free-tier AI provider registry (OpenAI-compatible + native Gemini)
AI_PROVIDERS: dict[str, dict[str, object]] = {
    "auto": {
        "id": "auto",
        "name": "SDA Inbuilt AI (Auto)",
        "short_name": "Inbuilt AI",
        "badge": "Built-in",
        "protocol": "auto",
        "base_url": "",
        "key_url": "",
        "env_vars": (),
        "default_model": "",
        "models": [],
        "description": "Uses the server's inbuilt AI key when configured (Gemini, Groq, OpenRouter, Mistral, or Hugging Face).",
    },
    "gemini": {
        "id": "gemini",
        "name": "Google Gemini (Free Tier)",
        "short_name": "Gemini",
        "badge": "Free Tier",
        "protocol": "gemini",
        "base_url": "",
        "key_url": "https://aistudio.google.com/apikey",
        "env_vars": ("GEMINI_API_KEY", "GOOGLE_API_KEY", "api_key"),
        "default_model": DEFAULT_GEMINI_MODEL,
        "models": ["gemini-2.5-flash", "gemini-2.5-flash-lite"],
        "description": "Fast multimodal AI from Google AI Studio with generous free tier.",
    },
    "groq": {
        "id": "groq",
        "name": "Groq Cloud (Free & Fast)",
        "short_name": "Groq",
        "badge": "Free Tier",
        "protocol": "openai",
        "base_url": "https://api.groq.com/openai/v1",
        "key_url": "https://console.groq.com/keys",
        "env_vars": ("GROQ_API_KEY",),
        "default_model": "llama-3.3-70b-versatile",
        "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
        "description": "Ultra-fast open models (Llama 3.3) with free API key from Groq Console.",
    },
    "openrouter": {
        "id": "openrouter",
        "name": "OpenRouter (Free Models)",
        "short_name": "OpenRouter",
        "badge": "Free Models",
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "key_url": "https://openrouter.ai/keys",
        "env_vars": ("OPENROUTER_API_KEY",),
        "default_model": "meta-llama/llama-3.3-70b-instruct:free",
        "models": [
            "meta-llama/llama-3.3-70b-instruct:free",
            "google/gemma-3-27b-it:free",
            "deepseek/deepseek-chat:free",
        ],
        "description": "One key for multiple free open-source models across providers.",
    },
    "mistral": {
        "id": "mistral",
        "name": "Mistral AI (Free Experiment)",
        "short_name": "Mistral",
        "badge": "Free Tier",
        "protocol": "openai",
        "base_url": "https://api.mistral.ai/v1",
        "key_url": "https://console.mistral.ai/api-keys",
        "env_vars": ("MISTRAL_API_KEY",),
        "default_model": "mistral-small-latest",
        "models": ["mistral-small-latest", "open-mistral-nemo"],
        "description": "Strong multilingual reasoning models with Mistral's free experiment plan.",
    },
    "huggingface": {
        "id": "huggingface",
        "name": "Hugging Face (Free Inference)",
        "short_name": "Hugging Face",
        "badge": "Free Tier",
        "protocol": "openai",
        "base_url": "https://router.huggingface.co/v1",
        "key_url": "https://huggingface.co/settings/tokens",
        "env_vars": ("HF_API_KEY", "HUGGINGFACE_API_KEY"),
        "default_model": "Qwen/Qwen2.5-7B-Instruct",
        "models": ["Qwen/Qwen2.5-7B-Instruct", "meta-llama/Llama-3.1-8B-Instruct"],
        "description": "Free inference router tokens from Hugging Face account settings.",
    },
}

_PLACEHOLDER_KEYS = {
    "your_api_key_here",
    "your_actual_gemini_api_key",
    "your_sarvam_api_key_here",
    "your_groq_api_key_here",
    "your_openrouter_api_key_here",
}


def get_provider_env_key(provider_id: str) -> str:
    """Return a configured server-side env API key for a given provider ID."""
    meta = AI_PROVIDERS.get(provider_id)
    if not meta:
        return ""
    for env_var in meta.get("env_vars", ()):
        val = os.getenv(str(env_var), "").strip().strip('"').strip("'")
        if val and val not in _PLACEHOLDER_KEYS:
            return val
    return ""


def get_inbuilt_ai_provider() -> tuple[str, str, str]:
    """Return (provider_id, api_key, default_model) for the first configured inbuilt server key."""
    for pid in ("gemini", "groq", "openrouter", "mistral", "huggingface"):
        key = get_provider_env_key(pid)
        if key:
            meta = AI_PROVIDERS[pid]
            model = str(meta["default_model"])
            if pid == "gemini":
                model = get_gemini_model()
            return pid, key, model
    return "", "", ""


def get_public_ai_providers() -> list[dict[str, object]]:
    """Return frontend-safe provider metadata (never exposes secret values)."""
    items: list[dict[str, object]] = []
    for pid, meta in AI_PROVIDERS.items():
        server_configured = (
            bool(get_inbuilt_ai_provider()[0])
            if pid == "auto"
            else bool(get_provider_env_key(pid))
        )
        items.append(
            {
                "id": pid,
                "name": meta["name"],
                "short_name": meta["short_name"],
                "badge": meta["badge"],
                "key_url": meta["key_url"],
                "default_model": meta["default_model"],
                "models": list(meta["models"]),
                "description": meta["description"],
                "server_configured": server_configured,
            }
        )
    return items

