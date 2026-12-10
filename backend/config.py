"""Centralized configuration and safe logging setup for the Travel Planner backend."""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _resolve_path(raw: str | None, default_rel: str) -> Path:
    target = Path(raw.strip()) if raw and raw.strip() else Path(default_rel)
    if not target.is_absolute():
        return (BACKEND_DIR / target).resolve()
    return target.resolve()


def _default_host() -> str:
    explicit = os.getenv("HOST", "").strip()
    if explicit:
        return explicit
    if any(os.getenv(k) for k in ("RENDER", "RAILWAY_ENVIRONMENT", "FLY_APP_NAME", "DYNO")):
        return "0.0.0.0"
    return "127.0.0.1"


def _normalize_samesite(raw: str | None, cookie_secure: bool) -> str:
    val = (raw or "").strip().lower()
    if not val:
        return "None" if cookie_secure else "Lax"
    if val == "none":
        return "None"
    if val == "strict":
        return "Strict"
    return "Lax"


@dataclass(frozen=True)
class Settings:
    """Immutable application settings loaded from environment variables."""

    host: str = field(default_factory=_default_host)
    port: int = field(default_factory=lambda: _parse_int(os.getenv("PORT"), 8000))
    cors_allowed_origins: List[str] = field(
        default_factory=lambda: [
            o.strip().strip('"').strip("'").rstrip("/")
            for o in os.getenv(
                "CORS_ALLOWED_ORIGINS", "http://localhost:3000,http://localhost:5173"
            ).split(",")
            if o.strip().strip('"').strip("'")
        ]
    )
    max_request_bytes: int = field(
        default_factory=lambda: _parse_int(os.getenv("MAX_REQUEST_BYTES"), 1048576)
    )
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper())

    db_path: Path = field(
        default_factory=lambda: _resolve_path(
            os.getenv("DB_PATH"), "database/travel_planner.db"
        )
    )
    database_url: str = field(
        default_factory=lambda: os.getenv("DATABASE_URL", "").strip()
    )

    secret_key: str = field(
        default_factory=lambda: os.getenv("SECRET_KEY") or secrets.token_hex(32)
    )
    session_ttl_hours: int = field(
        default_factory=lambda: _parse_int(os.getenv("SESSION_TTL_HOURS"), 24)
    )
    session_cookie_name: str = field(
        default_factory=lambda: os.getenv("SESSION_COOKIE_NAME", "travel_session")
    )
    cookie_secure: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("COOKIE_SECURE"), False)
    )
    cookie_samesite: str = field(
        default_factory=lambda: _normalize_samesite(
            os.getenv("COOKIE_SAMESITE"),
            _parse_bool(os.getenv("COOKIE_SECURE"), False),
        )
    )
    rate_limit_requests: int = field(
        default_factory=lambda: _parse_int(os.getenv("RATE_LIMIT_REQUESTS"), 120)
    )
    rate_limit_window_seconds: int = field(
        default_factory=lambda: _parse_int(os.getenv("RATE_LIMIT_WINDOW_SECONDS"), 60)
    )

    groq_api_key: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", "").strip())
    groq_model: str = field(
        default_factory=lambda: os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
    )
    groq_base_url: str = field(
        default_factory=lambda: os.getenv(
            "GROQ_BASE_URL", "https://api.groq.com/openai/v1/chat/completions"
        ).strip()
    )
    groq_timeout_seconds: int = field(
        default_factory=lambda: _parse_int(os.getenv("GROQ_TIMEOUT_SECONDS"), 30)
    )
    groq_max_retries: int = field(
        default_factory=lambda: _parse_int(os.getenv("GROQ_MAX_RETRIES"), 2)
    )

    embedding_backend: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_BACKEND", "auto").strip().lower()
    )
    hf_api_token: str = field(
        default_factory=lambda: (
            os.getenv("HF_API_TOKEN") or os.getenv("HUGGINGFACEHUB_API_TOKEN") or ""
        ).strip()
    )
    hf_embedding_model: str = field(
        default_factory=lambda: os.getenv(
            "HF_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
        ).strip()
    )
    faiss_index_dir: Path = field(
        default_factory=lambda: _resolve_path(
            os.getenv("FAISS_INDEX_DIR"), "knowledge_base/faiss_index"
        )
    )
    knowledge_base_dir: Path = field(
        default_factory=lambda: _resolve_path(
            os.getenv("KNOWLEDGE_BASE_DIR"), "knowledge_base"
        )
    )

    external_api_timeout_seconds: int = field(
        default_factory=lambda: _parse_int(os.getenv("EXTERNAL_API_TIMEOUT_SECONDS"), 10)
    )
    openweather_api_key: str = field(
        default_factory=lambda: os.getenv("OPENWEATHER_API_KEY", "").strip()
    )
    gnews_api_key: str = field(default_factory=lambda: os.getenv("GNEWS_API_KEY", "").strip())
    newsapi_key: str = field(default_factory=lambda: os.getenv("NEWSAPI_KEY", "").strip())
    ticketmaster_api_key: str = field(
        default_factory=lambda: os.getenv("TICKETMASTER_API_KEY", "").strip()
    )
    eventbrite_token: str = field(
        default_factory=lambda: os.getenv("EVENTBRITE_TOKEN", "").strip()
    )
    amadeus_client_id: str = field(
        default_factory=lambda: os.getenv("AMADEUS_CLIENT_ID", "").strip()
    )
    amadeus_client_secret: str = field(
        default_factory=lambda: os.getenv("AMADEUS_CLIENT_SECRET", "").strip()
    )
    rapidapi_key: str = field(default_factory=lambda: os.getenv("RAPIDAPI_KEY", "").strip())
    rentrip_api_key: str = field(default_factory=lambda: os.getenv("RENTRIP_API_KEY", "").strip())
    rentrip_api_base_url: str = field(
        default_factory=lambda: os.getenv("RENTRIP_API_BASE_URL", "").strip()
    )


_settings_instance: Settings | None = None


def get_settings(reload: bool = False) -> Settings:
    """Return cached Settings instance (or reload from current environment)."""
    global _settings_instance
    if reload or _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance


def configure_logging(level_name: str | None = None) -> logging.Logger:
    """Configure application-wide safe logging."""
    level_str = (level_name or get_settings().log_level).upper()
    level = getattr(logging, level_str, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    return logging.getLogger("travel_planner")
