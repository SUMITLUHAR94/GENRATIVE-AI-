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

APP_TITLE = "Study Bhooot"
APP_SUBTITLE = "Just A Really Very Intelligent Study-mate"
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
