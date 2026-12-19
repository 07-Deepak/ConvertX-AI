from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")


def _secret(name: str, default: str = "") -> str:
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st

        if name in st.secrets:
            return str(st.secrets[name]).strip()
    except Exception:
        pass
    return default


def _int_setting(name: str, default: int, minimum: int = 1) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, value)


DATABASE_PATH = Path(os.getenv("CONVERTX_DATABASE", PROJECT_ROOT / "convertx.db")).expanduser()
STORAGE_ROOT = Path(os.getenv("CONVERTX_STORAGE", PROJECT_ROOT / "storage")).expanduser()
UPLOADS_DIR = STORAGE_ROOT / "uploads"
CONVERTED_DIR = STORAGE_ROOT / "converted"
TEMP_DIR = STORAGE_ROOT / "temp"
BACKUPS_DIR = STORAGE_ROOT / "backups"
MAX_FILE_SIZE_MB = _int_setting("CONVERTX_MAX_FILE_SIZE_MB", 25)
MAX_SESSION_UPLOAD_MB = _int_setting("CONVERTX_MAX_SESSION_UPLOAD_MB", 100)
RETENTION_DAYS = _int_setting("CONVERTX_RETENTION_DAYS", 30)
LOG_LEVEL = os.getenv("CONVERTX_LOG_LEVEL", "INFO").upper()
CLAMAV_MANDATORY = os.getenv("CONVERTX_CLAMAV_MANDATORY", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
GEMINI_API_KEY = _secret("GEMINI_API_KEY", "")
GEMINI_MODEL = _secret("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_TIMEOUT_SECONDS = _int_setting("GEMINI_TIMEOUT_SECONDS", 60)
GEMINI_MAX_RETRIES = _int_setting("GEMINI_MAX_RETRIES", 3)

for directory in (STORAGE_ROOT, UPLOADS_DIR, CONVERTED_DIR, TEMP_DIR, BACKUPS_DIR):
    directory.mkdir(parents=True, exist_ok=True)
