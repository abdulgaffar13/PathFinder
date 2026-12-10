"""HTTP request routing, JSON serialization, auth guards, and centralized error handling."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from agents.coordinator import CoordinatorAgent
from ai.groq_client import GroqClient
from ai.rag_pipeline import RAGPipeline
from auth import AuthService, AuthenticationError, ConflictError
from config import Settings, get_settings
from database import DatabaseManager
from saved_trips import OwnershipError, SavedTripsService
from security import RateLimiter, build_clear_cookie, build_session_cookie, sanitize_log_data
from services.event_service import EventService
from services.hotel_service import HotelService
from services.news_service import NewsService
from services.rental_service import RentalService
from services.rentals.rental_validator import validate_rental_search_payload
from services.transport_service import TransportService
from services.travel_service import TravelService
from services.weather_service import WeatherService
from session_manager import SessionManager
from travel_history import TravelHistoryService
from user_service import NotFoundError, UserService
from validators import ValidationError, validate_travel_preferences

logger = logging.getLogger("travel_planner.router")


@dataclass
class HTTPResponse:
    """Structured HTTP response returned by APIRouter."""

    status_code: int
    body: dict[str, Any]
    headers: dict[str, str] | None = None


class PayloadTooLargeError(Exception):
    """Raised when request body exceeds configured MAX_REQUEST_BYTES."""


class ApplicationContext:
    """Wires together database, services, RAG pipeline, auth, and multi-agent coordinator."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.db = DatabaseManager(self.settings.db_path, database_url=self.settings.database_url)
        self.db.init_schema()

        self.session_manager = SessionManager(self.db, ttl_hours=self.settings.session_ttl_hours)
        self.auth_service = AuthService(self.db, self.session_manager)
        self.user_service = UserService(self.db)
        self.history_service = TravelHistoryService(self.db)
        self.saved_trips_service = SavedTripsService(self.db, self.history_service)

        self.groq_client = GroqClient(self.settings)
        self.rag_pipeline = RAGPipeline(settings=self.settings, groq_client=self.groq_client)

        self.travel_service = TravelService(self.settings)
        self.weather_service = WeatherService(self.settings)
        self.news_service = NewsService(self.settings)
        self.transport_service = TransportService(self.settings)
        self.hotel_service = HotelService(self.settings)
        self.event_service = EventService(self.settings)
        self.rental_service = RentalService(self.settings)

        self.coordinator = CoordinatorAgent(
            groq_client=self.groq_client,
            rag_pipeline=self.rag_pipeline,
            travel_service=self.travel_service,
            weather_service=self.weather_service,
            news_service=self.news_service,
            transport_service=self.transport_service,
            hotel_service=self.hotel_service,
            event_service=self.event_service,
            rental_service=self.rental_service,
            saved_trips_service=self.saved_trips_service,
        )
        self.rate_limiter = RateLimiter(
            max_requests=self.settings.rate_limit_requests,
            window_seconds=self.settings.rate_limit_window_seconds,
        )


def _extract_token(headers: dict[str, str], cookie_name: str) -> str | None:
    """Extract session token from Authorization: Bearer <token> or Cookie header."""
    auth_header = headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        tok = auth_header[7:].strip()
        if tok:
            return tok

    cookie_header = headers.get("cookie", "")
    for part in cookie_header.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            if k.strip() == cookie_name:
                val = v.strip()
                if val:
                    return val
    return None


class APIRouter:
    """Framework-free REST API router for the Travel Planner backend."""

    def __init__(self, ctx: ApplicationContext) -> None:
        self.ctx = ctx
        self._trip_item_re = re.compile(r"^/api/trips/([^/]+)$")
        self._trip_dup_re = re.compile(r"^/api/trips/([^/]+)/duplicate$")
        self._trip_vers_re = re.compile(r"^/api/trips/([^/]+)/versions$")
        self._trip_ver_item_re = re.compile(r"^/api/trips/([^/]+)/versions/([^/]+)$")

    def dispatch(
        self,
        method: str,
        raw_path: str,
        headers: dict[str, str],
        raw_body: bytes,
        client_ip: str = "127.0.0.1",
    ) -> HTTPResponse:
        """Route an HTTP request, enforce rate limits & auth, and return structured JSON."""
        norm_headers = {k.lower(): v for k, v in headers.items()}
        parsed_url = urlparse(raw_path)
        path = parsed_url.path.rstrip("/") or "/"
        query = parse_qs(parsed_url.query)

        # Rate limiting
        allowed, retry_after = self.ctx.rate_limiter.allow(client_ip)
        if not allowed:
            return HTTPResponse(
                429,
                {"success": False, "error": "Rate limit exceeded. Please retry shortly."},
                headers={"Retry-After": str(retry_after)},
            )

        # Request size restriction
        if len(raw_body) > self.ctx.settings.max_request_bytes:
            return HTTPResponse(
                413,
                {"success": False, "error": "Request payload exceeds maximum allowed size."},
            )

        payload: dict[str, Any] = {}
        if raw_body:
            try:
                decoded = json.loads(raw_body.decode("utf-8"))
                if not isinstance(decoded, dict):
                    return HTTPResponse(
                        400, {"success": False, "error": "Request JSON body must be an object."}
                    )
                payload = decoded
            except (UnicodeDecodeError, json.JSONDecodeError):
                return HTTPResponse(400, {"success": False, "error": "Malformed JSON request body."})

        logger.debug(
            "%s %s payload=%s",
            method,
            path,
            sanitize_log_data(payload),
        )

        token = _extract_token(norm_headers, self.ctx.settings.session_cookie_name)
        user_agent = norm_headers.get("user-agent", "")

        try:
            return self._route(method.upper(), path, query, payload, token, client_ip, user_agent)
        except ValidationError as exc:
            return HTTPResponse(
                400,
                {
                    "success": False,
                    "error": exc.message,
                    "field_errors": exc.field_errors,
                },
            )
        except ConflictError as exc:
            return HTTPResponse(409, {"success": False, "error": str(exc)})
        except AuthenticationError as exc:
            return HTTPResponse(401, {"success": False, "error": str(exc)})
        except OwnershipError as exc:
            return HTTPResponse(403, {"success": False, "error": str(exc)})
        except NotFoundError as exc:
            return HTTPResponse(404, {"success": False, "error": str(exc)})
        except Exception:
            logger.exception("Unhandled error handling %s %s", method, path)
            return HTTPResponse(
                500,
                {"success": False, "error": "An internal server error occurred."},
            )

    def _require_auth(self, token: str | None) -> dict[str, Any]:
        return self.ctx.auth_service.authenticate_request(token)

    def _route(
        self,
        method: str,
        path: str,
        query: dict[str, list[str]],
        payload: dict[str, Any],
        token: str | None,
        client_ip: str,
        user_agent: str,
    ) -> HTTPResponse:
        # Root & Health
        if method == "GET" and path == "/":
            return HTTPResponse(
                200,
                {
                    "success": True,
                    "service": "PATH FINDER Backend API",
                    "status": "running",
                    "health": "/api/health",
                },
            )

        if method == "GET" and path == "/api/health":
            return HTTPResponse(
                200,
                {
                    "success": True,
                    "status": "healthy",
                    "database_backend": self.ctx.db.backend_name,
                    "groq_configured": self.ctx.groq_client.is_configured(),
                    "embeddings": self.ctx.rag_pipeline.embeddings.status,
                    "vector_store": self.ctx.rag_pipeline.vector_store.status,
                    "faiss_chunks_indexed": self.ctx.rag_pipeline.vector_store.size,
                },
            )

        # Auth routes
        if method == "POST" and path == "/api/auth/register":
            res = self.ctx.auth_service.register(payload, ip_address=client_ip, user_agent=user_agent)
            cookie = build_session_cookie(
                self.ctx.settings.session_cookie_name,
                res["session"]["session_token"],
                res["session"]["max_age_seconds"],
                secure=self.ctx.settings.cookie_secure,
                same_site=self.ctx.settings.cookie_samesite,
            )
            return HTTPResponse(201, {"success": True, **res}, headers={"Set-Cookie": cookie})

        if method == "POST" and path == "/api/auth/login":
            res = self.ctx.auth_service.login(payload, ip_address=client_ip, user_agent=user_agent)
            cookie = build_session_cookie(
                self.ctx.settings.session_cookie_name,
                res["session"]["session_token"],
                res["session"]["max_age_seconds"],
                secure=self.ctx.settings.cookie_secure,
                same_site=self.ctx.settings.cookie_samesite,
            )
            return HTTPResponse(200, {"success": True, **res}, headers={"Set-Cookie": cookie})

        if method == "POST" and path == "/api/auth/logout":
            self.ctx.auth_service.logout(token)
            clear_cookie = build_clear_cookie(
                self.ctx.settings.session_cookie_name,
                secure=self.ctx.settings.cookie_secure,
                same_site=self.ctx.settings.cookie_samesite,
            )
            return HTTPResponse(
                200,
                {"success": True, "message": "Logged out successfully."},
                headers={"Set-Cookie": clear_cookie},
            )

        if method == "GET" and path == "/api/auth/me":
            user = self._require_auth(token)
            return HTTPResponse(200, {"success": True, "user": user})

        # User routes
        if path == "/api/user/profile":
            user = self._require_auth(token)
            if method == "GET":
                return HTTPResponse(200, {"success": True, **self.ctx.user_service.get_profile(user["user_id"])})
            if method == "PUT":
                updated = self.ctx.user_service.update_profile(user["user_id"], payload)
                return HTTPResponse(200, {"success": True, **updated})

        if method == "GET" and path == "/api/user/history":
            user = self._require_auth(token)
            raw_limit = (query.get("limit") or ["50"])[0]
            try:
                limit = int(raw_limit)
            except (TypeError, ValueError) as exc:
                raise ValidationError("limit must be a valid integer.", {"limit": "Must be an integer."}) from exc
            items = self.ctx.history_service.get_user_history(user["user_id"], limit=limit)
            return HTTPResponse(200, {"success": True, "history": items})

        # Rental search history (GET)
        if method == "GET" and path == "/api/travel/rentals/history":
            user = self._require_auth(token)
            items = self.ctx.history_service.get_rental_search_history(user["user_id"])
            return HTTPResponse(200, {"success": True, "history": items})

        # Travel planning routes (protected)
        if path.startswith("/api/travel/"):
            user = self._require_auth(token)
            if method != "POST":
                return HTTPResponse(405, {"success": False, "error": "Method not allowed."})

            if path == "/api/travel/destinations":
                prefs = validate_travel_preferences(payload, require_destination=False)
                data = self.ctx.coordinator.destination_agent.run(prefs)
                return HTTPResponse(200, {"success": True, "data": data})

            if path == "/api/travel/generate":
                plan = self.ctx.coordinator.generate_travel_plan(payload, user_id=user["user_id"])
                self.ctx.history_service.record_event(
                    user_id=user["user_id"],
                    trip_id=plan.get("saved_trip_id"),
                    action="plan_generated",
                    summary=f"Generated AI plan for {plan['selected_destination']} ({plan['preferences']['duration_days']} days)",
                )
                return HTTPResponse(200, {"success": True, "data": plan})

            if path == "/api/travel/generate/core":
                core_plan = self.ctx.coordinator.generate_core_plan(payload, user_id=user["user_id"])
                self.ctx.history_service.record_event(
                    user_id=user["user_id"],
                    trip_id=core_plan.get("saved_trip_id"),
                    action="core_plan_generated",
                    summary=f"Generated core itinerary & budget for {core_plan['selected_destination']} ({core_plan['preferences']['duration_days']} days)",
                )
                return HTTPResponse(200, {"success": True, "data": core_plan})

            if path == "/api/travel/route-exploration":
                prefs = validate_travel_preferences(payload, require_destination=True)
                data = self.ctx.coordinator.route_exploration_agent.run(prefs, prefs["destination"])
                return HTTPResponse(200, {"success": True, "data": data})

            if path == "/api/travel/itinerary":
                prefs = validate_travel_preferences(payload, require_destination=True)
                data = self.ctx.coordinator.itinerary_agent.run(prefs, prefs["destination"])
                return HTTPResponse(200, {"success": True, "data": data})

            if path == "/api/travel/budget":
                prefs = validate_travel_preferences(payload, require_destination=False)
                dest = prefs["destination"] or "Jaipur"
                nights = max(1, int(prefs.get("duration_days", 3)) - 1)
                group_budget = float(prefs.get("effective_group_budget") or prefs["budget"])
                max_nightly = round((group_budget * 0.45) / nights, 2)
                trans = self.ctx.transport_service.search_transport(
                    prefs["starting_location"], dest, prefs["start_date"], prefs["travelers"]
                )
                hotels = self.ctx.hotel_service.search_hotels(
                    dest, prefs["accommodation_category"], max_price_per_night=max_nightly, limit=20
                )
                itin = self.ctx.coordinator.itinerary_agent.run(prefs, dest)
                data = self.ctx.coordinator.budget_agent.run(
                    prefs,
                    transport_options=trans.get("options", []),
                    hotel_options=hotels.get("hotels", []),
                    itinerary_days=itin.get("days", []),
                )
                return HTTPResponse(200, {"success": True, "data": data})

            if path == "/api/travel/transport":
                prefs = validate_travel_preferences(payload, require_destination=True)
                shared_transport = self.ctx.transport_service.search_transport(
                    prefs["starting_location"],
                    prefs["destination"],
                    prefs["start_date"],
                    prefs["travelers"],
                )
                avail = self.ctx.coordinator.transport_agent.run(
                    prefs, prefs["destination"], transport_data=shared_transport
                )
                route = self.ctx.coordinator.route_agent.run(
                    prefs, prefs["destination"], transport_data=shared_transport
                )
                return HTTPResponse(
                    200,
                    {"success": True, "data": {"availability": avail, "route_optimization": route}},
                )

            if path == "/api/travel/hotels":
                prefs = validate_travel_preferences(payload, require_destination=True)
                nights = max(1, int(prefs.get("duration_days", 3)) - 1)
                max_nightly = round((float(prefs.get("budget", 15000)) * 0.4) / nights, 2)
                shared_hotels = self.ctx.hotel_service.search_hotels(
                    city=prefs["destination"],
                    category=prefs["accommodation_category"],
                    max_price_per_night=max_nightly,
                    limit=6,
                )
                rec = self.ctx.coordinator.accommodation_agent.run(
                    prefs, prefs["destination"], hotel_data=shared_hotels
                )
                details = self.ctx.coordinator.hotel_details_agent.run(
                    prefs, prefs["destination"], hotel_data=shared_hotels
                )
                return HTTPResponse(
                    200,
                    {"success": True, "data": {"recommendations": rec, "hotel_details": details}},
                )

            if path == "/api/travel/events":
                prefs = validate_travel_preferences(payload, require_destination=True)
                data = self.ctx.coordinator.event_agent.run(prefs, prefs["destination"])
                return HTTPResponse(200, {"success": True, "data": data})

            if path == "/api/travel/weather":
                prefs = validate_travel_preferences(payload, require_destination=True)
                data = self.ctx.coordinator.climate_agent.run(prefs, prefs["destination"])
                return HTTPResponse(200, {"success": True, "data": data})

            if path == "/api/travel/news":
                prefs = validate_travel_preferences(payload, require_destination=True)
                data = self.ctx.coordinator.news_agent.run(prefs, prefs["destination"])
                return HTTPResponse(200, {"success": True, "data": data})

            if path == "/api/travel/rentals":
                prefs = validate_travel_preferences(payload, require_destination=True)
                data = self.ctx.coordinator.vehicle_rental_agent.run(prefs, prefs["destination"])
                return HTTPResponse(200, {"success": True, "data": data})

            if path == "/api/travel/rentals/search":
                query_obj = validate_rental_search_payload(payload)
                res = self.ctx.rental_service.search_rentals(
                    city=query_obj.pickup_city,
                    duration_days=query_obj.duration_days,
                    preferred_type=query_obj.vehicle_category,
                    pickup_location=query_obj.pickup_location,
                    pickup_datetime=query_obj.pickup_datetime,
                    return_datetime=query_obj.return_datetime,
                    budget_min=query_obj.budget_min,
                    budget_max=query_obj.budget_max,
                    travelers=query_obj.travelers,
                    special_requirements=query_obj.special_requirements,
                )
                rentrip = res.get("rentrip") or {}
                data = {
                    "agent": "VehicleRentalAgent",
                    "status": res.get("status", "external_redirect_and_estimates"),
                    "destination": query_obj.pickup_city,
                    "is_verified_live": res.get("is_verified_live", False),
                    "city_supported": rentrip.get("city_supported", False),
                    "rentrip": rentrip,
                    "verified_vehicles": res.get("verified_vehicles", []),
                    "missing_configuration": res.get("missing_configuration", []),
                    "options": res.get("options", []),
                    "rental_advice": res.get("note", ""),
                }
                if payload.get("log_redirect") or payload.get("save_search"):
                    search_id = self.ctx.history_service.record_rental_search(
                        user_id=user["user_id"],
                        trip_id=payload.get("trip_id") or None,
                        provider="RenTrip",
                        vehicle_category=query_obj.vehicle_category,
                        destination_city=query_obj.pickup_city,
                        pickup_location=query_obj.pickup_location,
                        pickup_datetime=query_obj.pickup_datetime,
                        return_datetime=query_obj.return_datetime,
                        external_booking_url=rentrip.get("official_url", "https://www.rentrip.in/"),
                        integration_mode=rentrip.get("integration_mode", "external_booking_redirect"),
                    )
                    data["logged_search_id"] = search_id
                return HTTPResponse(200, {"success": True, "data": data})

        # RAG endpoints (protected)
        if method == "POST" and path == "/api/rag/query":
            self._require_auth(token)
            query_text = str(payload.get("query", "")).strip()
            if not query_text:
                raise ValidationError("query is required.", {"query": "Provide a non-empty search query."})
            raw_top_k = payload.get("top_k", 5)
            try:
                top_k = 5 if raw_top_k is None else int(raw_top_k)
            except (TypeError, ValueError) as exc:
                raise ValidationError("top_k must be an integer.", {"top_k": "Must be an integer."}) from exc
            res = self.ctx.rag_pipeline.retrieve(
                query=query_text,
                top_k=top_k,
                city=payload.get("city"),
                category=payload.get("category"),
            )
            return HTTPResponse(200, {"success": True, "data": res})

        if method == "POST" and path == "/api/rag/documents":
            self._require_auth(token)
            title = str(payload.get("title", "")).strip()
            content = str(payload.get("content", "")).strip()
            if not title or not content:
                raise ValidationError("title and content are required.")
            res = self.ctx.rag_pipeline.add_knowledge_document(
                title=title,
                content=content,
                category=str(payload.get("category", "travel_guide")),
                city=str(payload.get("city", "")),
                state=str(payload.get("state", "")),
            )
            return HTTPResponse(201, {"success": True, "data": res})

        # Saved trips routes (protected + strict ownership)
        if path == "/api/trips":
            user = self._require_auth(token)
            if method == "POST":
                created = self.ctx.saved_trips_service.create_trip(user["user_id"], payload)
                return HTTPResponse(201, {"success": True, **created})
            if method == "GET":
                trips = self.ctx.saved_trips_service.list_trips(user["user_id"])
                return HTTPResponse(200, {"success": True, "trips": trips})

        m_dup = self._trip_dup_re.match(path)
        if m_dup and method == "POST":
            user = self._require_auth(token)
            dup = self.ctx.saved_trips_service.duplicate_trip(
                user["user_id"], m_dup.group(1), new_title=payload.get("title")
            )
            return HTTPResponse(201, {"success": True, **dup})

        m_vers = self._trip_vers_re.match(path)
        if m_vers and method == "GET":
            user = self._require_auth(token)
            versions = self.ctx.saved_trips_service.list_versions(user["user_id"], m_vers.group(1))
            return HTTPResponse(200, {"success": True, "versions": versions})

        m_ver_item = self._trip_ver_item_re.match(path)
        if m_ver_item and method == "GET":
            user = self._require_auth(token)
            version = self.ctx.saved_trips_service.get_version(
                user["user_id"], m_ver_item.group(1), m_ver_item.group(2)
            )
            return HTTPResponse(200, {"success": True, "version": version})

        m_trip = self._trip_item_re.match(path)
        if m_trip:
            user = self._require_auth(token)
            trip_id = m_trip.group(1)
            if method == "GET":
                return HTTPResponse(200, {"success": True, **self.ctx.saved_trips_service.get_trip(user["user_id"], trip_id)})
            if method == "PUT":
                return HTTPResponse(
                    200, {"success": True, **self.ctx.saved_trips_service.update_trip(user["user_id"], trip_id, payload)}
                )
            if method == "DELETE":
                confirm_q = (query.get("confirm") or ["false"])[0].lower() == "true"
                confirm = bool(payload.get("confirm", False)) or confirm_q
                res = self.ctx.saved_trips_service.delete_trip(user["user_id"], trip_id, confirm=confirm)
                return HTTPResponse(200, {"success": True, **res})

        return HTTPResponse(404, {"success": False, "error": f"Endpoint not found: {method} {path}"})
