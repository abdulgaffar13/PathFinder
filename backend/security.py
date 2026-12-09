"""Security primitives: bcrypt password hashing, opaque session tokens, rate limiting, and safe logging."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any

import bcrypt

SENSITIVE_KEYS = {
    "password",
    "confirm_password",
    "current_password",
    "new_password",
    "password_hash",
    "token",
    "session_token",
    "session_id",
    "authorization",
    "cookie",
    "api_key",
    "groq_api_key",
    "hf_api_token",
    "secret_key",
}


def hash_password(password: str) -> str:
    """Hash a plain-text password securely using bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(password.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plain-text password against a stored bcrypt hash."""
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def generate_secure_token(n_bytes: int = 32) -> str:
    """Generate a cryptographically secure URL-safe random token."""
    return secrets.token_urlsafe(n_bytes)


def hash_session_token(token: str) -> str:
    """Hash raw session token with SHA-256 before storing or querying in SQLite."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_compare(a: str, b: str) -> bool:
    """Constant-time string comparison to reduce timing side-channels."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _normalize_same_site(same_site: str | None) -> str:
    raw = (same_site or "Lax").strip().lower()
    if raw == "none":
        return "None"
    if raw == "strict":
        return "Strict"
    return "Lax"


def build_session_cookie(
    name: str,
    value: str,
    max_age_seconds: int,
    secure: bool = False,
    same_site: str = "Lax",
) -> str:
    """Build an HttpOnly session cookie string with configurable SameSite attribute."""
    normalized_same_site = _normalize_same_site(same_site)
    effective_secure = bool(secure) or normalized_same_site == "None"
    parts = [
        f"{name}={value}",
        "Path=/",
        f"Max-Age={max_age_seconds}",
        "HttpOnly",
        f"SameSite={normalized_same_site}",
    ]
    if effective_secure:
        parts.append("Secure")
    return "; ".join(parts)


def build_clear_cookie(
    name: str,
    secure: bool = False,
    same_site: str = "Lax",
) -> str:
    """Build a Set-Cookie header value that immediately expires the session cookie."""
    normalized_same_site = _normalize_same_site(same_site)
    effective_secure = bool(secure) or normalized_same_site == "None"
    parts = [
        f"{name}=",
        "Path=/",
        "Max-Age=0",
        "HttpOnly",
        f"SameSite={normalized_same_site}",
    ]
    if effective_secure:
        parts.append("Secure")
    return "; ".join(parts)


def sanitize_log_data(payload: Any) -> Any:
    """Recursively mask sensitive fields before writing payloads to logs."""
    if isinstance(payload, dict):
        sanitized: dict[str, Any] = {}
        for k, v in payload.items():
            if str(k).lower() in SENSITIVE_KEYS:
                sanitized[k] = "***REDACTED***"
            else:
                sanitized[k] = sanitize_log_data(v)
        return sanitized
    if isinstance(payload, list):
        return [sanitize_log_data(item) for item in payload]
    return payload


class RateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by client identifier."""

    def __init__(self, max_requests: int = 120, window_seconds: int = 60) -> None:
        self.max_requests = max(1, max_requests)
        self.window_seconds = max(1, window_seconds)
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) for the given client key."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])))
                return False, retry_after
            bucket.append(now)
            return True, 0
