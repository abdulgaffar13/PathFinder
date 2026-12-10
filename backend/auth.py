"""Authentication service: registration, login, logout, and authenticated user lookup."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from database import DatabaseManager
from security import hash_password, verify_password
from session_manager import SessionManager
from validators import ValidationError, validate_login_payload, validate_registration_payload


class AuthenticationError(Exception):
    """Raised when credentials or session authentication fail."""


class ConflictError(Exception):
    """Raised when attempting to register a duplicate unique resource."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sanitize_user_row(row: dict[str, Any]) -> dict[str, Any]:
    """Strip sensitive fields like password_hash before returning user profile."""
    return {
        "user_id": row["user_id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row.get("role", "user"),
        "home_city": row.get("home_city", ""),
        "preferred_currency": row.get("preferred_currency", "INR"),
        "created_at": row.get("created_at", ""),
        "updated_at": row.get("updated_at", ""),
    }


class AuthService:
    """Handles user registration, credential verification, and session issuance."""

    def __init__(self, db: DatabaseManager, session_manager: SessionManager) -> None:
        self.db = db
        self.session_manager = session_manager

    def register(
        self, payload: dict[str, Any], ip_address: str = "", user_agent: str = ""
    ) -> dict[str, Any]:
        """Validate fields, hash password with bcrypt, persist user + preferences, and start session."""
        cleaned = validate_registration_payload(payload)
        existing = self.db.fetch_one(
            "SELECT user_id FROM Users WHERE LOWER(email) = LOWER(?)", (cleaned["email"],)
        )
        if existing is not None:
            raise ConflictError("An account with this email address already exists.")

        user_id = f"usr_{uuid.uuid4().hex[:16]}"
        pref_id = f"pref_{uuid.uuid4().hex[:16]}"
        now_iso = _utc_now_iso()
        pw_hash = hash_password(cleaned["password"])

        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO Users (
                        user_id, full_name, email, password_hash, role,
                        home_city, preferred_currency, is_active, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'user', '', 'INR', 1, ?, ?)
                    """,
                    (user_id, cleaned["full_name"], cleaned["email"], pw_hash, now_iso, now_iso),
                )
                conn.execute(
                    """
                    INSERT INTO User_Preferences (
                        preference_id, user_id, preferred_travel_style,
                        preferred_accommodation, preferred_transport,
                        dietary_preferences, accessibility_needs,
                        interests_json, budget_range_json, updated_at
                    ) VALUES (?, ?, 'balanced', 'standard', 'train', '', '', '[]', '{}', ?)
                    """,
                    (pref_id, user_id, now_iso),
                )
        except self.db.integrity_errors as exc:
            raise ConflictError("An account with this email address already exists.") from exc

        session_info = self.session_manager.create_session(
            user_id=user_id, ip_address=ip_address, user_agent=user_agent
        )
        user_row = self.db.fetch_one("SELECT * FROM Users WHERE user_id = ?", (user_id,))
        assert user_row is not None
        return {"user": _sanitize_user_row(user_row), "session": session_info}

    def login(
        self, payload: dict[str, Any], ip_address: str = "", user_agent: str = ""
    ) -> dict[str, Any]:
        """Verify email/password and issue a fresh session token (session fixation safe)."""
        cleaned = validate_login_payload(payload)
        user_row = self.db.fetch_one(
            "SELECT * FROM Users WHERE LOWER(email) = LOWER(?)", (cleaned["email"],)
        )
        if user_row is None:
            raise AuthenticationError(
                "No account found with this email address. Please create an account first."
            )
        if not user_row.get("is_active"):
            raise AuthenticationError("This account is inactive.")

        if not verify_password(cleaned["password"], user_row["password_hash"]):
            raise AuthenticationError("Incorrect password. Please try again.")

        # Always generate a fresh session identifier on login to defeat session fixation.
        session_info = self.session_manager.create_session(
            user_id=user_row["user_id"], ip_address=ip_address, user_agent=user_agent
        )
        return {"user": _sanitize_user_row(user_row), "session": session_info}

    def logout(self, raw_token: str | None) -> bool:
        """Invalidate the active session token."""
        if not raw_token:
            raise AuthenticationError("No active session token provided.")
        revoked = self.session_manager.revoke_session(raw_token)
        if not revoked:
            raise AuthenticationError("Session is invalid or already expired.")
        return True

    def authenticate_request(self, raw_token: str | None) -> dict[str, Any]:
        """Return authenticated user context for a request or raise AuthenticationError."""
        session_row = self.session_manager.validate_session(raw_token)
        if session_row is None:
            raise AuthenticationError("Authentication required or session expired.")
        return {
            "user_id": session_row["user_id"],
            "full_name": session_row["full_name"],
            "email": session_row["email"],
            "role": session_row["role"],
            "home_city": session_row["home_city"],
            "preferred_currency": session_row["preferred_currency"],
            "csrf_token": session_row["csrf_token"],
            "session_expires_at": session_row["expires_at"],
        }
