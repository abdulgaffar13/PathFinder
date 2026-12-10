"""Saved trips CRUD, plan versioning, and normalized SQLite3 persistence with ownership enforcement."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from database import DatabaseManager
from travel_history import TravelHistoryService
from user_service import NotFoundError
from validators import ValidationError, validate_travel_preferences


class OwnershipError(Exception):
    """Raised when a user tries to access or mutate another user's trip."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val) if val is not None else default
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val) if val is not None else default
    except (TypeError, ValueError):
        return default


class SavedTripsService:
    """Manages saved travel plans, normalized child records, and immutable plan versions."""

    def __init__(self, db: DatabaseManager, history_service: TravelHistoryService) -> None:
        self.db = db
        self.history = history_service

    def _verify_trip_ownership(self, user_id: str, trip_id: str) -> dict[str, Any]:
        row = self.db.fetch_one(
            "SELECT * FROM Travel_Plans WHERE trip_id = ? AND is_deleted = 0",
            (trip_id,),
        )
        if row is None:
            raise NotFoundError("Travel plan not found.")
        if row["user_id"] != user_id:
            raise OwnershipError("You do not have permission to access this travel plan.")
        return row

    _CHILD_TABLES = (
        "Destinations",
        "Itinerary_Details",
        "Budget_Breakdown",
        "Accommodation_Details",
        "Transportation_Details",
        "Vehicle_Rentals",
        "Destination_Events",
        "Travel_Alerts",
    )

    def _delete_normalized_details(self, conn: Any, trip_id: str, version_id: str) -> None:
        for table in self._CHILD_TABLES:
            conn.execute(
                f"DELETE FROM {table} WHERE trip_id = ? AND version_id = ?",
                (trip_id, version_id),
            )

    def _insert_version_and_details(
        self,
        conn: Any,
        trip_id: str,
        user_id: str,
        version_number: int,
        change_note: str,
        preferences: dict[str, Any],
        plan_output: dict[str, Any],
    ) -> str:
        version_id = f"ver_{uuid.uuid4().hex[:16]}"
        now_iso = _utc_now_iso()
        conn.execute(
            """
            INSERT INTO Plan_Versions (
                version_id, trip_id, version_number, change_note,
                preferences_json, coordinator_output_json, created_by, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                version_id,
                trip_id,
                version_number,
                change_note,
                json.dumps(preferences, ensure_ascii=False),
                json.dumps(plan_output, ensure_ascii=False),
                user_id,
                now_iso,
            ),
        )
        self._insert_normalized_details(conn, trip_id, version_id, preferences, plan_output)
        return version_id

    def _insert_normalized_details(
        self,
        conn: Any,
        trip_id: str,
        version_id: str,
        preferences: dict[str, Any],
        plan_output: dict[str, Any],
    ) -> None:

        # 1. Destinations
        dest_section = plan_output.get("destinations") or {}
        dest_list = (dest_section.get("recommendations") or []) if isinstance(dest_section, dict) else []
        if not isinstance(dest_list, list):
            dest_list = []
        selected_dest = str(
            plan_output.get("selected_destination") or preferences.get("destination") or ""
        ).lower()
        for d in dest_list:
            if not isinstance(d, dict):
                continue
            city = str(d.get("city") or d.get("name") or "")
            conn.execute(
                """
                INSERT INTO Destinations (
                    destination_id, trip_id, version_id, city, state, country,
                    description, recommendation_reasons_json, attractions_json,
                    estimated_expense, is_selected, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"dst_{uuid.uuid4().hex[:14]}",
                    trip_id,
                    version_id,
                    city,
                    str(d.get("state", "")),
                    str(d.get("country", "India")),
                    str(d.get("description", "")),
                    json.dumps(d.get("recommendation_reasons", []), ensure_ascii=False),
                    json.dumps(d.get("top_attractions", d.get("attractions", [])), ensure_ascii=False),
                    _safe_float(d.get("estimated_expense_inr", d.get("estimated_expense", 0))),
                    1 if city and city.lower() == selected_dest else 0,
                    json.dumps(d, ensure_ascii=False),
                ),
            )

        # 2. Itinerary_Details
        itin_section = plan_output.get("itinerary") or {}
        days = (itin_section.get("days") or []) if isinstance(itin_section, dict) else []
        if not isinstance(days, list):
            days = []
        for idx, day in enumerate(days, start=1):
            if not isinstance(day, dict):
                continue
            conn.execute(
                """
                INSERT INTO Itinerary_Details (
                    itinerary_id, trip_id, version_id, day_number, trip_date,
                    morning_json, afternoon_json, evening_json, meals_rest_json,
                    accommodation_summary, daily_estimated_cost, events_json, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"itn_{uuid.uuid4().hex[:14]}",
                    trip_id,
                    version_id,
                    _safe_int(day.get("day_number"), idx),
                    str(day.get("date", "")),
                    json.dumps(day.get("morning", []), ensure_ascii=False),
                    json.dumps(day.get("afternoon", []), ensure_ascii=False),
                    json.dumps(day.get("evening", []), ensure_ascii=False),
                    json.dumps(day.get("food_and_rest_breaks", day.get("meals_rest", [])), ensure_ascii=False),
                    str(day.get("accommodation", "")),
                    _safe_float(day.get("daily_estimated_cost_inr", day.get("daily_estimated_cost", 0))),
                    json.dumps(day.get("events", []), ensure_ascii=False),
                    json.dumps(day, ensure_ascii=False),
                ),
            )

        # 3. Budget_Breakdown
        budget = plan_output.get("budget") or {}
        if isinstance(budget, dict) and budget:
            conn.execute(
                """
                INSERT INTO Budget_Breakdown (
                    budget_id, trip_id, version_id, total_estimated_budget,
                    cost_per_person, daily_budget, remaining_budget, currency,
                    categories_json, alternatives_json, price_verification_notes, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"bdg_{uuid.uuid4().hex[:14]}",
                    trip_id,
                    version_id,
                    _safe_float(budget.get("total_estimated_budget")),
                    _safe_float(budget.get("cost_per_person")),
                    _safe_float(budget.get("daily_budget")),
                    _safe_float(budget.get("remaining_budget")),
                    str(budget.get("currency", preferences.get("currency", "INR"))),
                    json.dumps(budget.get("category_breakdown", {}), ensure_ascii=False),
                    json.dumps(budget.get("budget_friendly_alternatives", []), ensure_ascii=False),
                    str(budget.get("verification_summary", "")),
                    json.dumps(budget, ensure_ascii=False),
                ),
            )

        # 4. Accommodation_Details
        accomm = plan_output.get("accommodation") or {}
        hotel_details = plan_output.get("hotel_details") or {}
        stays = []
        if isinstance(hotel_details, dict) and hotel_details.get("hotels"):
            stays = hotel_details.get("hotels", [])
        elif isinstance(accomm, dict) and accomm.get("recommendations"):
            stays = accomm.get("recommendations", [])
        for stay in stays:
            if not isinstance(stay, dict):
                continue
            conn.execute(
                """
                INSERT INTO Accommodation_Details (
                    accommodation_id, trip_id, version_id, hotel_name, category,
                    address, rating, price_per_night, total_price, amenities_json,
                    room_info_json, check_in_out_json, distance_info, booking_url,
                    is_verified, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"acc_{uuid.uuid4().hex[:14]}",
                    trip_id,
                    version_id,
                    str(stay.get("name") or stay.get("hotel_name") or "Accommodation"),
                    str(stay.get("category", "")),
                    str(stay.get("address", stay.get("area", ""))),
                    _safe_float(stay.get("guest_rating", stay.get("rating"))) or None,
                    _safe_float(stay.get("total_price_per_night_inr", stay.get("price_per_night_inr")))
                    or None,
                    _safe_float(stay.get("total_stay_cost_inr", stay.get("total_price"))) or None,
                    json.dumps(stay.get("amenities", []), ensure_ascii=False),
                    json.dumps(stay.get("room_types", []), ensure_ascii=False),
                    json.dumps(
                        {
                            "check_in": stay.get("check_in_time", ""),
                            "check_out": stay.get("check_out_time", ""),
                        },
                        ensure_ascii=False,
                    ),
                    str(stay.get("distance_to_city_center_km", "")),
                    str(stay.get("official_booking_link", stay.get("booking_url", ""))),
                    1 if stay.get("is_verified") else 0,
                    json.dumps(stay, ensure_ascii=False),
                ),
            )

        # 5. Transportation_Details
        trans_sec = plan_output.get("transportation") or {}
        trans_options = trans_sec.get("options", []) if isinstance(trans_sec, dict) else []
        for opt in trans_options:
            if not isinstance(opt, dict):
                continue
            conn.execute(
                """
                INSERT INTO Transportation_Details (
                    transport_id, trip_id, version_id, mode, provider,
                    departure_location, arrival_location, departure_time, arrival_time,
                    duration_minutes, stops, estimated_price, availability_status,
                    booking_url, is_verified, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"trn_{uuid.uuid4().hex[:14]}",
                    trip_id,
                    version_id,
                    str(opt.get("mode", "unknown")),
                    str(opt.get("provider", "")),
                    str(opt.get("departure_location", "")),
                    str(opt.get("arrival_location", "")),
                    str(opt.get("departure_time", "")),
                    str(opt.get("arrival_time", "")),
                    _safe_int(opt.get("duration_minutes")) or None,
                    _safe_int(opt.get("stops"), 0),
                    _safe_float(opt.get("estimated_price_inr", opt.get("estimated_price"))) or None,
                    str(opt.get("availability_status", "unavailable")),
                    str(opt.get("booking_link", opt.get("booking_url", ""))),
                    1 if opt.get("verified_availability") else 0,
                    json.dumps(opt, ensure_ascii=False),
                ),
            )

        # 6. Vehicle_Rentals
        rental_sec = plan_output.get("vehicle_rentals") or {}
        rentals = rental_sec.get("options", []) if isinstance(rental_sec, dict) else []
        for r in rentals:
            if not isinstance(r, dict):
                continue
            conn.execute(
                """
                INSERT INTO Vehicle_Rentals (
                    rental_id, trip_id, version_id, provider, vehicle_type,
                    estimated_cost, duration_days, pickup_location, deposit_info,
                    availability_status, booking_url, is_verified, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"rnt_{uuid.uuid4().hex[:14]}",
                    trip_id,
                    version_id,
                    str(r.get("provider", "Local Rental")),
                    str(r.get("vehicle_type", "car")),
                    _safe_float(r.get("estimated_cost_inr", r.get("estimated_cost"))) or None,
                    _safe_int(r.get("duration_days"), 1),
                    str(r.get("pickup_location", "")),
                    str(r.get("deposit_requirement", "")),
                    str(r.get("availability_status", "unverified")),
                    str(r.get("booking_link", "")),
                    1 if r.get("is_verified") else 0,
                    json.dumps(r, ensure_ascii=False),
                ),
            )

        # 7. Destination_Events
        events_sec = plan_output.get("events") or {}
        events = events_sec.get("events", []) if isinstance(events_sec, dict) else []
        for ev in events:
            if not isinstance(ev, dict):
                continue
            conn.execute(
                """
                INSERT INTO Destination_Events (
                    event_id, trip_id, version_id, event_name, category,
                    venue, event_date, estimated_price, official_url, is_verified, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"evt_{uuid.uuid4().hex[:14]}",
                    trip_id,
                    version_id,
                    str(ev.get("name", ev.get("event_name", "Event"))),
                    str(ev.get("category", "")),
                    str(ev.get("venue", "")),
                    str(ev.get("date", ev.get("event_date", ""))),
                    _safe_float(ev.get("price_inr", ev.get("estimated_price"))) or None,
                    str(ev.get("official_link", "")),
                    1 if ev.get("is_verified") else 0,
                    json.dumps(ev, ensure_ascii=False),
                ),
            )

        # 8. Travel_Alerts (from climate + news impact)
        climate_sec = plan_output.get("climate") or {}
        if isinstance(climate_sec, dict) and climate_sec.get("alerts"):
            for al in climate_sec.get("alerts", []):
                if not isinstance(al, dict):
                    continue
                conn.execute(
                    """
                    INSERT INTO Travel_Alerts (
                        alert_id, trip_id, version_id, alert_type, severity,
                        location, title, summary, source_url, published_at,
                        recommendations_json, raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"alt_{uuid.uuid4().hex[:14]}",
                        trip_id,
                        version_id,
                        "weather",
                        str(al.get("severity", "info")),
                        str(al.get("location", preferences.get("destination", ""))),
                        str(al.get("title", "Weather Advisory")),
                        str(al.get("summary", "")),
                        str(al.get("source_url", "")),
                        str(al.get("published_at", "")),
                        json.dumps(climate_sec.get("indoor_alternatives", []), ensure_ascii=False),
                        json.dumps(al, ensure_ascii=False),
                    ),
                )

        news_sec = plan_output.get("news_impact") or {}
        if isinstance(news_sec, dict):
            news_alerts = news_sec.get("alerts") if isinstance(news_sec.get("alerts"), list) else []
            news_items = news_sec.get("news_items") if isinstance(news_sec.get("news_items"), list) else []
            for item in news_alerts + news_items:
                if not isinstance(item, dict):
                    continue
                conn.execute(
                    """
                    INSERT INTO Travel_Alerts (
                        alert_id, trip_id, version_id, alert_type, severity,
                        location, title, summary, source_url, published_at,
                        recommendations_json, raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"alt_{uuid.uuid4().hex[:14]}",
                        trip_id,
                        version_id,
                        str(item.get("category", "news")),
                        str(item.get("severity", "info")),
                        str(item.get("affected_location", preferences.get("destination", ""))),
                        str(item.get("title", "Travel News")),
                        str(item.get("summary", item.get("description", ""))),
                        str(item.get("source_url", item.get("link", ""))),
                        str(item.get("published_at", "")),
                        json.dumps(item.get("recommendations", []), ensure_ascii=False),
                        json.dumps(item, ensure_ascii=False),
                    ),
                )

    def create_trip(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Save a new generated or user-provided travel plan with version 1."""
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a JSON object.")

        prefs_in = payload.get("preferences") if isinstance(payload.get("preferences"), dict) else payload
        normalized_prefs = validate_travel_preferences(prefs_in, require_destination=False)
        plan_output = payload.get("plan") or payload.get("travel_plan") or {}
        if not isinstance(plan_output, dict):
            raise ValidationError("plan must be a JSON object.")

        dest_city = (
            str(plan_output.get("selected_destination") or normalized_prefs["destination"] or "Undecided")
            .strip()
        )
        title = (
            str(payload.get("title") or normalized_prefs.get("trip_title") or "")
            .strip()
            or f"{normalized_prefs['starting_location']} to {dest_city} ({normalized_prefs['duration_days']} Days)"
        )
        trip_id = f"trp_{uuid.uuid4().hex[:16]}"
        now_iso = _utc_now_iso()

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO Travel_Plans (
                    trip_id, user_id, title, status, starting_location, destination_city,
                    start_date, end_date, duration_days, travelers_count, budget_total,
                    currency, preferences_json, current_version_id, is_deleted,
                    created_at, updated_at
                ) VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?)
                """,
                (
                    trip_id,
                    user_id,
                    title[:150],
                    normalized_prefs["starting_location"],
                    dest_city,
                    normalized_prefs["start_date"],
                    normalized_prefs["end_date"],
                    normalized_prefs["duration_days"],
                    normalized_prefs["travelers"],
                    normalized_prefs["budget"],
                    normalized_prefs["currency"],
                    json.dumps(normalized_prefs, ensure_ascii=False),
                    now_iso,
                    now_iso,
                ),
            )
            version_id = self._insert_version_and_details(
                conn=conn,
                trip_id=trip_id,
                user_id=user_id,
                version_number=1,
                change_note=str(payload.get("change_note", "Initial travel plan saved")),
                preferences=normalized_prefs,
                plan_output=plan_output,
            )
            conn.execute(
                "UPDATE Travel_Plans SET current_version_id = ? WHERE trip_id = ?",
                (version_id, trip_id),
            )
            self.history.record_event(
                user_id=user_id,
                trip_id=trip_id,
                action="trip_saved",
                summary=f"Saved travel plan '{title}' ({dest_city})",
                metadata={"version_id": version_id, "version_number": 1},
                conn=conn,
            )

        return self.get_trip(user_id, trip_id)

    def list_trips(self, user_id: str) -> list[dict[str, Any]]:
        """List all non-deleted trips belonging exclusively to user_id."""
        rows = self.db.fetch_all(
            """
            SELECT trip_id, user_id, title, status, starting_location, destination_city,
                   start_date, end_date, duration_days, travelers_count, budget_total,
                   currency, current_version_id, created_at, updated_at
            FROM Travel_Plans
            WHERE user_id = ? AND is_deleted = 0
            ORDER BY updated_at DESC
            """,
            (user_id,),
        )
        return rows

    def get_trip(self, user_id: str, trip_id: str) -> dict[str, Any]:
        """Retrieve a trip and its active version details after verifying ownership."""
        trip_row = self._verify_trip_ownership(user_id, trip_id)
        version_id = trip_row["current_version_id"]
        version_row = self.db.fetch_one(
            "SELECT * FROM Plan_Versions WHERE version_id = ? AND trip_id = ?",
            (version_id, trip_id),
        )
        plan_output = (
            json.loads(version_row["coordinator_output_json"])
            if version_row and version_row.get("coordinator_output_json")
            else {}
        )
        preferences = json.loads(trip_row["preferences_json"] or "{}")

        return {
            "trip": {
                "trip_id": trip_row["trip_id"],
                "user_id": trip_row["user_id"],
                "title": trip_row["title"],
                "status": trip_row["status"],
                "starting_location": trip_row["starting_location"],
                "destination_city": trip_row["destination_city"],
                "start_date": trip_row["start_date"],
                "end_date": trip_row["end_date"],
                "duration_days": trip_row["duration_days"],
                "travelers_count": trip_row["travelers_count"],
                "budget_total": trip_row["budget_total"],
                "currency": trip_row["currency"],
                "current_version_id": version_id,
                "current_version_number": version_row["version_number"] if version_row else 1,
                "preferences": preferences,
                "created_at": trip_row["created_at"],
                "updated_at": trip_row["updated_at"],
            },
            "plan": plan_output,
            "normalized_details": self._load_normalized_version_details(trip_id, version_id)
            if version_id
            else {},
        }

    def _load_normalized_version_details(self, trip_id: str, version_id: str) -> dict[str, Any]:
        return {
            "destinations": self.db.fetch_all(
                "SELECT * FROM Destinations WHERE trip_id = ? AND version_id = ?",
                (trip_id, version_id),
            ),
            "itinerary": self.db.fetch_all(
                "SELECT * FROM Itinerary_Details WHERE trip_id = ? AND version_id = ? ORDER BY day_number",
                (trip_id, version_id),
            ),
            "budget": self.db.fetch_one(
                "SELECT * FROM Budget_Breakdown WHERE trip_id = ? AND version_id = ?",
                (trip_id, version_id),
            ),
            "accommodations": self.db.fetch_all(
                "SELECT * FROM Accommodation_Details WHERE trip_id = ? AND version_id = ?",
                (trip_id, version_id),
            ),
            "transportations": self.db.fetch_all(
                "SELECT * FROM Transportation_Details WHERE trip_id = ? AND version_id = ?",
                (trip_id, version_id),
            ),
            "vehicle_rentals": self.db.fetch_all(
                "SELECT * FROM Vehicle_Rentals WHERE trip_id = ? AND version_id = ?",
                (trip_id, version_id),
            ),
            "events": self.db.fetch_all(
                "SELECT * FROM Destination_Events WHERE trip_id = ? AND version_id = ?",
                (trip_id, version_id),
            ),
            "alerts": self.db.fetch_all(
                "SELECT * FROM Travel_Alerts WHERE trip_id = ? AND version_id = ?",
                (trip_id, version_id),
            ),
        }

    def update_trip(self, user_id: str, trip_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Update a trip by creating a new historical Plan_Version without overwriting history."""
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a JSON object.")

        existing = self._verify_trip_ownership(user_id, trip_id)
        current_ver_row = self.db.fetch_one(
            "SELECT * FROM Plan_Versions WHERE version_id = ? AND trip_id = ?",
            (existing["current_version_id"], trip_id),
        )
        max_ver_row = self.db.fetch_one(
            "SELECT COALESCE(MAX(version_number), 0) AS max_ver FROM Plan_Versions WHERE trip_id = ?",
            (trip_id,),
        )
        next_version_number = (max_ver_row["max_ver"] if max_ver_row else 0) + 1

        old_prefs = json.loads(existing["preferences_json"] or "{}")
        merged_prefs_input = {**old_prefs, **(payload.get("preferences") or {})}
        normalized_prefs = validate_travel_preferences(merged_prefs_input, require_destination=False)

        old_plan = (
            json.loads(current_ver_row["coordinator_output_json"])
            if current_ver_row and current_ver_row.get("coordinator_output_json")
            else {}
        )
        new_plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else old_plan

        title = str(payload.get("title") or existing["title"]).strip()[:150]
        status = str(payload.get("status") or existing["status"]).strip()[:40]
        dest_city = (
            str(payload.get("destination_city") or new_plan.get("selected_destination") or normalized_prefs["destination"] or existing["destination_city"])
            .strip()
        )
        sync_in_place = bool(payload.get("sync_in_place")) and current_ver_row is not None
        now_iso = _utc_now_iso()

        with self.db.transaction() as conn:
            if sync_in_place:
                new_version_id = current_ver_row["version_id"]
                conn.execute(
                    """
                    UPDATE Plan_Versions
                    SET preferences_json = ?, coordinator_output_json = ?
                    WHERE version_id = ? AND trip_id = ?
                    """,
                    (
                        json.dumps(normalized_prefs, ensure_ascii=False),
                        json.dumps(new_plan, ensure_ascii=False),
                        new_version_id,
                        trip_id,
                    ),
                )
                self._delete_normalized_details(conn, trip_id, new_version_id)
                self._insert_normalized_details(conn, trip_id, new_version_id, normalized_prefs, new_plan)
            else:
                new_version_id = self._insert_version_and_details(
                    conn=conn,
                    trip_id=trip_id,
                    user_id=user_id,
                    version_number=next_version_number,
                    change_note=str(payload.get("change_note", f"Updated to version {next_version_number}")),
                    preferences=normalized_prefs,
                    plan_output=new_plan,
                )
            conn.execute(
                """
                UPDATE Travel_Plans
                SET title = ?, status = ?, starting_location = ?, destination_city = ?,
                    start_date = ?, end_date = ?, duration_days = ?, travelers_count = ?,
                    budget_total = ?, currency = ?, preferences_json = ?,
                    current_version_id = ?, updated_at = ?
                WHERE trip_id = ? AND user_id = ?
                """,
                (
                    title,
                    status,
                    normalized_prefs["starting_location"],
                    dest_city,
                    normalized_prefs["start_date"],
                    normalized_prefs["end_date"],
                    normalized_prefs["duration_days"],
                    normalized_prefs["travelers"],
                    normalized_prefs["budget"],
                    normalized_prefs["currency"],
                    json.dumps(normalized_prefs, ensure_ascii=False),
                    new_version_id,
                    now_iso,
                    trip_id,
                    user_id,
                ),
            )
            if not sync_in_place:
                self.history.record_event(
                    user_id=user_id,
                    trip_id=trip_id,
                    action="trip_updated",
                    summary=f"Updated trip '{title}' to version {next_version_number}",
                    metadata={"version_id": new_version_id, "version_number": next_version_number},
                    conn=conn,
                )

        return self.get_trip(user_id, trip_id)

    def duplicate_trip(
        self, user_id: str, trip_id: str, new_title: str | None = None
    ) -> dict[str, Any]:
        """Create an independent copy of an owned travel plan with full preferences and output."""
        source = self.get_trip(user_id, trip_id)
        src_trip = source["trip"]
        copy_title = (new_title or f"{src_trip['title']} (Copy)").strip()[:150]
        return self.create_trip(
            user_id=user_id,
            payload={
                "title": copy_title,
                "preferences": src_trip["preferences"],
                "plan": source["plan"],
                "change_note": f"Duplicated from trip {trip_id}",
            },
        )

    def delete_trip(self, user_id: str, trip_id: str, confirm: bool = False) -> dict[str, Any]:
        """Delete an owned trip only after explicit confirmation, recording an audit event."""
        if not confirm:
            raise ValidationError(
                "Trip deletion requires explicit confirmation (confirm=true).",
                {"confirm": "Set confirm=true to delete this travel plan."},
            )
        existing = self._verify_trip_ownership(user_id, trip_id)
        with self.db.transaction() as conn:
            self.history.record_event(
                user_id=user_id,
                trip_id=trip_id,
                action="trip_deleted",
                summary=f"Deleted travel plan '{existing['title']}'",
                metadata={"deleted_trip_id": trip_id, "destination": existing["destination_city"]},
                conn=conn,
            )
            conn.execute(
                "DELETE FROM Travel_Plans WHERE trip_id = ? AND user_id = ?",
                (trip_id, user_id),
            )
        return {"deleted": True, "trip_id": trip_id}

    def list_versions(self, user_id: str, trip_id: str) -> list[dict[str, Any]]:
        """List all historical versions of an owned travel plan."""
        self._verify_trip_ownership(user_id, trip_id)
        rows = self.db.fetch_all(
            """
            SELECT version_id, trip_id, version_number, change_note, created_by, created_at
            FROM Plan_Versions
            WHERE trip_id = ?
            ORDER BY version_number DESC
            """,
            (trip_id,),
        )
        return rows

    def get_version(self, user_id: str, trip_id: str, version_id: str) -> dict[str, Any]:
        """Retrieve a specific historical version of an owned travel plan."""
        self._verify_trip_ownership(user_id, trip_id)
        row = self.db.fetch_one(
            "SELECT * FROM Plan_Versions WHERE version_id = ? AND trip_id = ?",
            (version_id, trip_id),
        )
        if row is None:
            raise NotFoundError("Plan version not found.")
        return {
            "version_id": row["version_id"],
            "trip_id": row["trip_id"],
            "version_number": row["version_number"],
            "change_note": row["change_note"],
            "preferences": json.loads(row["preferences_json"] or "{}"),
            "plan": json.loads(row["coordinator_output_json"] or "{}"),
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "normalized_details": self._load_normalized_version_details(trip_id, version_id),
        }
