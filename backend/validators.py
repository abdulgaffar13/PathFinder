"""Input validation utilities and structured ValidationError exception."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

EMAIL_REGEX = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$"
)


class ValidationError(Exception):
    """Raised when request payload or query parameters fail validation."""

    def __init__(self, message: str, field_errors: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field_errors = field_errors or {}


def require_non_empty_str(
    data: dict[str, Any], key: str, label: str | None = None, max_len: int = 200
) -> str:
    """Validate and return a trimmed non-empty string field."""
    name = label or key
    val = data.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValidationError(f"{name} is required.", {key: f"{name} must be a non-empty string."})
    cleaned = val.strip()
    if len(cleaned) > max_len:
        raise ValidationError(
            f"{name} exceeds maximum length of {max_len}.",
            {key: f"Maximum {max_len} characters allowed."},
        )
    return cleaned


def validate_email(email: Any) -> str:
    """Validate and normalize an email address."""
    if not isinstance(email, str) or not email.strip():
        raise ValidationError("Email address is required.", {"email": "Email is required."})
    cleaned = email.strip().lower()
    local_part = cleaned.split("@", 1)[0] if "@" in cleaned else ""
    if (
        len(cleaned) > 254
        or not EMAIL_REGEX.match(cleaned)
        or ".." in local_part
        or local_part.startswith(".")
        or local_part.endswith(".")
    ):
        raise ValidationError(
            "Invalid email address format.", {"email": "Please provide a valid email address."}
        )
    return cleaned


def validate_password_strength(password: Any) -> str:
    """Enforce strong password rules (min 8 chars, upper, lower, digit, symbol)."""
    if not isinstance(password, str) or not password:
        raise ValidationError("Password is required.", {"password": "Password is required."})
    errors: list[str] = []
    if len(password) < 8:
        errors.append("at least 8 characters")
    if len(password) > 128:
        errors.append("at most 128 characters")
    if not any(c.isupper() for c in password):
        errors.append("one uppercase letter")
    if not any(c.islower() for c in password):
        errors.append("one lowercase letter")
    if not any(c.isdigit() for c in password):
        errors.append("one digit")
    if not any(not c.isalnum() for c in password):
        errors.append("one special character")
    if errors:
        msg = "Password must contain " + ", ".join(errors) + "."
        raise ValidationError(msg, {"password": msg})
    return password


def validate_registration_payload(payload: dict[str, Any]) -> dict[str, str]:
    """Validate user registration request fields."""
    if not isinstance(payload, dict):
        raise ValidationError("Invalid JSON object.")
    full_name = require_non_empty_str(payload, "full_name", "Full name", max_len=120)
    if len(full_name) < 2:
        raise ValidationError(
            "Full name must be at least 2 characters.",
            {"full_name": "Full name must be at least 2 characters."},
        )
    email = validate_email(payload.get("email"))
    password = validate_password_strength(payload.get("password"))
    confirm_password = payload.get("confirm_password")
    if not isinstance(confirm_password, str) or password != confirm_password:
        raise ValidationError(
            "Passwords do not match.",
            {"confirm_password": "Confirm password must match password."},
        )
    return {"full_name": full_name, "email": email, "password": password}


def validate_login_payload(payload: dict[str, Any]) -> dict[str, str]:
    """Validate login credentials payload."""
    if not isinstance(payload, dict):
        raise ValidationError("Invalid JSON object.")
    email = validate_email(payload.get("email"))
    password = payload.get("password")
    if not isinstance(password, str) or not password:
        raise ValidationError("Password is required.", {"password": "Password is required."})
    return {"email": email, "password": password}


def parse_iso_date(value: Any, field_name: str) -> date:
    """Parse YYYY-MM-DD ISO date string."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} is required.", {field_name: "Date is required (YYYY-MM-DD)."})
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValidationError(
            f"{field_name} must be in YYYY-MM-DD format.",
            {field_name: "Invalid date format; expected YYYY-MM-DD."},
        ) from exc


def validate_travel_preferences(payload: dict[str, Any], require_destination: bool = False) -> dict[str, Any]:
    """Validate and normalize travel planning preferences."""
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a JSON object.")

    starting_location = require_non_empty_str(
        payload, "starting_location", "Starting location", max_len=100
    )
    destination = ""
    if payload.get("destination") is not None:
        if not isinstance(payload.get("destination"), str):
            raise ValidationError("Destination must be a string.", {"destination": "Must be a string."})
        destination = payload["destination"].strip()
    if require_destination and not destination:
        raise ValidationError("Destination is required.", {"destination": "Destination is required."})

    start_date_obj = parse_iso_date(payload.get("start_date"), "start_date")
    end_date_raw = payload.get("end_date")
    duration_raw = payload.get("duration_days")

    if end_date_raw:
        end_date_obj = parse_iso_date(end_date_raw, "end_date")
        if end_date_obj < start_date_obj:
            raise ValidationError(
                "end_date cannot be earlier than start_date.",
                {"end_date": "Must be on or after start_date."},
            )
        duration_days = (end_date_obj - start_date_obj).days + 1
    elif duration_raw is not None:
        try:
            duration_days = int(duration_raw)
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                "duration_days must be an integer.", {"duration_days": "Must be an integer."}
            ) from exc
        if duration_days < 1 or duration_days > 60:
            raise ValidationError(
                "duration_days must be between 1 and 60.",
                {"duration_days": "Must be between 1 and 60 days."},
            )
        from datetime import timedelta

        end_date_obj = start_date_obj + timedelta(days=duration_days - 1)
    else:
        raise ValidationError(
            "Either end_date or duration_days is required.",
            {"end_date": "Provide end_date or duration_days."},
        )

    if duration_days > 60:
        raise ValidationError(
            "Trip duration cannot exceed 60 days.",
            {"duration_days": "Maximum supported duration is 60 days."},
        )

    try:
        budget = float(payload.get("budget", 0))
    except (TypeError, ValueError) as exc:
        raise ValidationError("budget must be a valid number.", {"budget": "Must be numeric."}) from exc
    if budget <= 0 or budget > 100_000_000:
        raise ValidationError(
            "budget must be greater than 0.",
            {"budget": "Provide a positive realistic budget."},
        )

    try:
        travelers = int(payload.get("travelers", 1))
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            "travelers must be an integer.", {"travelers": "Must be an integer."}
        ) from exc
    if travelers < 1 or travelers > 30:
        raise ValidationError(
            "travelers must be between 1 and 30.",
            {"travelers": "Must be between 1 and 30."},
        )

    raw_scope = str(payload.get("budget_scope", "group") or "group").strip().lower()
    if raw_scope not in {"group", "per_person"}:
        raise ValidationError(
            "budget_scope must be 'group' or 'per_person'.",
            {"budget_scope": "Choose 'group' or 'per_person'."},
        )
    effective_group_budget = round(budget if raw_scope == "group" else budget * travelers, 2)

    interests_raw = payload.get("interests", [])
    if isinstance(interests_raw, str):
        interests = [x.strip() for x in interests_raw.split(",") if x.strip()]
    elif isinstance(interests_raw, list):
        interests = [str(x).strip() for x in interests_raw if str(x).strip()]
    else:
        raise ValidationError("interests must be a list or comma-separated string.")

    transport_prefs = payload.get("transport_preferences", [])
    if isinstance(transport_prefs, str):
        transport_prefs = [x.strip().lower() for x in transport_prefs.split(",") if x.strip()]
    elif isinstance(transport_prefs, list):
        transport_prefs = [str(x).strip().lower() for x in transport_prefs if str(x).strip()]
    else:
        transport_prefs = []

    return {
        "starting_location": starting_location,
        "destination": destination,
        "start_date": start_date_obj.isoformat(),
        "end_date": end_date_obj.isoformat(),
        "duration_days": duration_days,
        "budget": round(budget, 2),
        "budget_scope": raw_scope,
        "effective_group_budget": effective_group_budget,
        "currency": str(payload.get("currency", "INR")).strip().upper() or "INR",
        "travelers": travelers,
        "travel_type": str(payload.get("travel_type", "leisure")).strip().lower() or "leisure",
        "accommodation_category": str(payload.get("accommodation_category", "standard")).strip().lower()
        or "standard",
        "interests": interests[:15],
        "transport_preferences": transport_prefs,
        "accessibility_needs": str(payload.get("accessibility_needs", "")).strip(),
        "dietary_preferences": str(payload.get("dietary_preferences", "")).strip(),
        "include_vehicle_rental": bool(payload.get("include_vehicle_rental", False)),
        "vehicle_type_preference": str(payload.get("vehicle_type_preference", "")).strip().lower(),
        "nationality": str(payload.get("nationality", "indian")).strip().lower() or "indian",
        "save_plan": bool(payload.get("save_plan", False)),
        "trip_title": str(payload.get("trip_title", "")).strip()[:150],
    }
