"""Comprehensive unit, integration, security, and HTTP API tests using isolated temp databases."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import requests

# Ensure backend/ is importable when running unittest from any cwd
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from ai.groq_client import GroqClient, GroqResponseError, GroqUnavailableError
from api_router import APIRouter, ApplicationContext
from config import Settings
from main import make_handler_class
from http.server import ThreadingHTTPServer


def _build_test_settings(tmp_dir: Path, groq_api_key: str = "") -> Settings:
    return Settings(
        host="127.0.0.1",
        port=0,
        cors_allowed_origins=["http://localhost:3000"],
        max_request_bytes=1048576,
        log_level="WARNING",
        db_path=tmp_dir / "test_travel.db",
        secret_key="test-secret-key",
        session_ttl_hours=24,
        session_cookie_name="travel_session",
        cookie_secure=False,
        rate_limit_requests=500,
        rate_limit_window_seconds=60,
        groq_api_key=groq_api_key,
        groq_model="llama-3.3-70b-versatile",
        groq_base_url="https://api.groq.com/openai/v1/chat/completions",
        groq_timeout_seconds=5,
        groq_max_retries=0,
        embedding_backend="local_hash",
        hf_api_token="",
        hf_embedding_model="sentence-transformers/all-MiniLM-L6-v2",
        faiss_index_dir=tmp_dir / "faiss_index",
        knowledge_base_dir=BACKEND_ROOT / "knowledge_base",
        external_api_timeout_seconds=3,
    )


class TestTravelPlannerBackend(unittest.TestCase):
    """Covers all 20 required end-to-end backend workflows on an isolated temp DB & index."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.settings = _build_test_settings(self.tmp_dir)
        self.ctx = ApplicationContext(self.settings)
        self.router = APIRouter(self.ctx)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _call(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        token: str | None = None,
    ):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        return self.router.dispatch(method, path, headers, raw, client_ip="127.0.0.1")

    def _register_user(self, email: str = "alice@example.com", name: str = "Alice Traveler") -> tuple[str, str]:
        resp = self._call(
            "POST",
            "/api/auth/register",
            {
                "full_name": name,
                "email": email,
                "password": "StrongPass!123",
                "confirm_password": "StrongPass!123",
            },
        )
        self.assertEqual(resp.status_code, 201, resp.body)
        return resp.body["session"]["session_token"], resp.body["user"]["user_id"]

    # 1. User registration + 2. Duplicate email registration
    def test_01_02_registration_and_duplicate_email(self) -> None:
        resp1 = self._call(
            "POST",
            "/api/auth/register",
            {
                "full_name": "Alice Traveler",
                "email": "alice@example.com",
                "password": "StrongPass!123",
                "confirm_password": "StrongPass!123",
            },
        )
        self.assertEqual(resp1.status_code, 201)
        self.assertNotIn("password_hash", resp1.body["user"])
        self.assertIn("Set-Cookie", resp1.headers or {})

        # Verify password was hashed in SQLite, never stored plain-text
        row = self.ctx.db.fetch_one("SELECT password_hash FROM Users WHERE email = ?", ("alice@example.com",))
        self.assertIsNotNone(row)
        self.assertNotEqual(row["password_hash"], "StrongPass!123")
        self.assertTrue(row["password_hash"].startswith("$2"))

        # Duplicate email
        resp2 = self._call(
            "POST",
            "/api/auth/register",
            {
                "full_name": "Alice Two",
                "email": "ALICE@example.com",
                "password": "StrongPass!123",
                "confirm_password": "StrongPass!123",
            },
        )
        self.assertEqual(resp2.status_code, 409)

    # 3. Login valid + 4. Login invalid + 5. Logout + 6. Session expiration + 7. Protected API access
    def test_03_04_05_06_07_auth_lifecycle_and_protected_access(self) -> None:
        # 7. Unauthenticated request blocked
        unauth = self._call("GET", "/api/trips")
        self.assertEqual(unauth.status_code, 401)
        unauth_me = self._call("GET", "/api/auth/me")
        self.assertEqual(unauth_me.status_code, 401)

        token1, user_id = self._register_user("bob@example.com", "Bob Explorer")

        # 4. Invalid login
        bad_login = self._call(
            "POST",
            "/api/auth/login",
            {"email": "bob@example.com", "password": "WrongPassword!1"},
        )
        self.assertEqual(bad_login.status_code, 401)

        # 3. Valid login issues a fresh session token (session fixation protection)
        good_login = self._call(
            "POST",
            "/api/auth/login",
            {"email": "bob@example.com", "password": "StrongPass!123"},
        )
        self.assertEqual(good_login.status_code, 200)
        token2 = good_login.body["session"]["session_token"]
        self.assertNotEqual(token1, token2)

        me = self._call("GET", "/api/auth/me", token=token2)
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.body["user"]["user_id"], user_id)

        # 5. Logout prevents reuse
        logout = self._call("POST", "/api/auth/logout", token=token2)
        self.assertEqual(logout.status_code, 200)
        reused = self._call("GET", "/api/auth/me", token=token2)
        self.assertEqual(reused.status_code, 401)

        # 6. Session expiration
        expired_sess = self.ctx.session_manager.create_session(user_id=user_id, ttl_hours=-1)
        expired_resp = self._call("GET", "/api/auth/me", token=expired_sess["session_token"])
        self.assertEqual(expired_resp.status_code, 401)

    # 8. Travel preference validation
    def test_08_travel_preference_validation(self) -> None:
        token, _ = self._register_user("val@example.com")
        invalid_resp = self._call(
            "POST",
            "/api/travel/generate",
            {
                "starting_location": "Delhi",
                "destination": "Jaipur",
                "start_date": "2027-01-15",
                "end_date": "2027-01-10",  # before start_date
                "budget": -500,
            },
            token=token,
        )
        self.assertEqual(invalid_resp.status_code, 400)
        self.assertIn("field_errors", invalid_resp.body)

    # 9. Coordinator Agent + 10. Individual agents + 11. Budget calculations + 19. External API failure handling
    @patch("services.weather_service.requests.get", side_effect=requests.ConnectionError("offline"))
    @patch("services.news_service.requests.get", side_effect=requests.ConnectionError("offline"))
    def test_09_10_11_19_coordinator_individual_agents_budget_and_api_failures(self, _mock_news, _mock_weather) -> None:
        token, _ = self._register_user("coord@example.com")
        prefs = {
            "starting_location": "Delhi",
            "destination": "Jaipur",
            "start_date": "2027-01-15",
            "duration_days": 3,
            "budget": 30000,
            "travelers": 2,
            "travel_type": "family",
            "accommodation_category": "standard",
            "interests": ["fort", "heritage"],
            "include_vehicle_rental": True,
            "save_plan": True,
            "trip_title": "Jaipur Family Weekend",
        }
        res = self._call("POST", "/api/travel/generate", prefs, token=token)
        self.assertEqual(res.status_code, 200, res.body)
        plan = res.body["data"]

        # Coordinator executed all 12 agents cleanly
        self.assertEqual(plan["selected_destination"], "Jaipur")
        self.assertEqual(len(plan["execution_plan"]), 12)
        self.assertEqual(len(plan["itinerary"]["days"]), 3)
        self.assertFalse(plan["transportation"]["live_tracking_supported"])

        # External API failures handled gracefully without fabricating live data
        self.assertEqual(plan["climate"]["forecast_status"], "unavailable")
        self.assertEqual(plan["news_impact"]["status"], "unavailable")
        self.assertEqual(plan["news_impact"]["news_items"], [])
        self.assertEqual(plan["events"]["status"], "unavailable")
        self.assertEqual(plan["events"]["events"], [])

        # 11. Budget arithmetic checks
        budget = plan["budget"]
        self.assertAlmostEqual(
            budget["remaining_budget"],
            round(budget["user_budget"] - budget["total_estimated_budget"], 2),
            places=2,
        )
        self.assertAlmostEqual(budget["cost_per_person"], round(budget["total_estimated_budget"] / 2, 2), places=2)
        self.assertIn("transportation", budget["category_breakdown"])
        self.assertIn("accommodation", budget["category_breakdown"])

        # Individual agent endpoint checks
        dest_resp = self._call("POST", "/api/travel/destinations", prefs, token=token)
        self.assertEqual(dest_resp.status_code, 200)
        itin_resp = self._call("POST", "/api/travel/itinerary", prefs, token=token)
        self.assertEqual(itin_resp.status_code, 200)
        hotel_resp = self._call("POST", "/api/travel/hotels", prefs, token=token)
        self.assertEqual(hotel_resp.status_code, 200)
        rental_resp = self._call("POST", "/api/travel/rentals", prefs, token=token)
        self.assertEqual(rental_resp.status_code, 200)

        # Saved automatically because save_plan=True
        self.assertIn("saved_trip_id", plan)

    # 12. RAG retrieval & knowledge base update
    def test_12_rag_retrieval_and_update(self) -> None:
        token, _ = self._register_user("rag@example.com")
        res = self._call(
            "POST",
            "/api/rag/query",
            {"query": "Red Fort Delhi opening hours", "city": "Delhi", "top_k": 3},
            token=token,
        )
        self.assertEqual(res.status_code, 200)
        data = res.body["data"]
        self.assertFalse(data["empty"])
        self.assertGreater(len(data["results"]), 0)
        self.assertTrue(any("attractions.json" in s for s in data["sources"]))

        # Empty / unmatched query handling
        empty_res = self.ctx.rag_pipeline.retrieve("")
        self.assertTrue(empty_res["empty"])

        # Adding custom knowledge document updates FAISS index
        before_count = self.ctx.rag_pipeline.vector_store.size
        add_res = self._call(
            "POST",
            "/api/rag/documents",
            {
                "title": "Hampi Heritage Note",
                "content": "Hampi in Karnataka features Vijayanagara ruins and Virupaksha Temple.",
                "city": "Hampi",
                "state": "Karnataka",
            },
            token=token,
        )
        self.assertEqual(add_res.status_code, 201)
        self.assertGreater(add_res.body["data"]["total_chunks"], before_count)
        # Clean up test-generated guide file in knowledge_base/guides
        guide_file = BACKEND_ROOT / "knowledge_base" / "guides" / "hampi_heritage_note.md"
        if guide_file.exists():
            guide_file.unlink()

    # 13-18. Saved trips CRUD, versions, duplicate, delete, history, and ownership restrictions
    @patch("services.weather_service.requests.get", side_effect=requests.ConnectionError("offline"))
    @patch("services.news_service.requests.get", side_effect=requests.ConnectionError("offline"))
    def test_13_to_18_trips_history_versions_and_ownership(self, _n, _w) -> None:
        token_a, _ = self._register_user("owner@example.com", "Owner User")
        token_b, _ = self._register_user("intruder@example.com", "Other User")

        # 13. Save travel plan
        plan_resp = self._call(
            "POST",
            "/api/travel/generate",
            {
                "starting_location": "Mumbai",
                "destination": "Goa",
                "start_date": "2027-02-01",
                "duration_days": 2,
                "budget": 20000,
                "travelers": 2,
                "save_plan": True,
                "trip_title": "Goa Getaway",
            },
            token=token_a,
        )
        self.assertEqual(plan_resp.status_code, 200)
        trip_id = plan_resp.body["data"]["saved_trip_id"]

        # 14. Retrieve travel history & saved trips
        trips_list = self._call("GET", "/api/trips", token=token_a)
        self.assertEqual(trips_list.status_code, 200)
        self.assertEqual(len(trips_list.body["trips"]), 1)

        history_resp = self._call("GET", "/api/user/history", token=token_a)
        self.assertEqual(history_resp.status_code, 200)
        self.assertGreaterEqual(len(history_resp.body["history"]), 1)

        # 18. Ownership enforcement: User B cannot view, update, duplicate, or delete User A's trip
        self.assertEqual(self._call("GET", f"/api/trips/{trip_id}", token=token_b).status_code, 403)
        self.assertEqual(
            self._call("PUT", f"/api/trips/{trip_id}", {"title": "Hijacked"}, token=token_b).status_code,
            403,
        )
        self.assertEqual(
            self._call("POST", f"/api/trips/{trip_id}/duplicate", {}, token=token_b).status_code,
            403,
        )
        self.assertEqual(
            self._call("DELETE", f"/api/trips/{trip_id}", {"confirm": True}, token=token_b).status_code,
            403,
        )

        # 15. Update preserves historical version 1 and creates version 2
        upd = self._call(
            "PUT",
            f"/api/trips/{trip_id}",
            {"title": "Goa Getaway Extended", "change_note": "Adjusted title"},
            token=token_a,
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.body["trip"]["current_version_number"], 2)

        versions = self._call("GET", f"/api/trips/{trip_id}/versions", token=token_a)
        self.assertEqual(versions.status_code, 200)
        self.assertEqual(len(versions.body["versions"]), 2)
        v1_id = versions.body["versions"][-1]["version_id"]
        v1_detail = self._call("GET", f"/api/trips/{trip_id}/versions/{v1_id}", token=token_a)
        self.assertEqual(v1_detail.status_code, 200)
        self.assertEqual(v1_detail.body["version"]["version_number"], 1)

        # 16. Duplicate trip
        dup = self._call("POST", f"/api/trips/{trip_id}/duplicate", {"title": "Goa Clone"}, token=token_a)
        self.assertEqual(dup.status_code, 201)
        dup_id = dup.body["trip"]["trip_id"]
        self.assertNotEqual(dup_id, trip_id)

        # 17. Delete trip requires confirmation
        no_conf = self._call("DELETE", f"/api/trips/{trip_id}", {"confirm": False}, token=token_a)
        self.assertEqual(no_conf.status_code, 400)
        deleted = self._call("DELETE", f"/api/trips/{trip_id}", {"confirm": True}, token=token_a)
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self._call("GET", f"/api/trips/{trip_id}", token=token_a).status_code, 404)

    # 20. Invalid or malformed AI responses
    def test_20_invalid_or_malformed_ai_responses(self) -> None:
        settings_with_key = _build_test_settings(self.tmp_dir, groq_api_key="gsk_test_dummy_key")
        client = GroqClient(settings_with_key)

        class FakeResp:
            def __init__(self, status_code: int, payload: dict):
                self.status_code = status_code
                self._payload = payload
                self.headers = {}

            def json(self):
                return self._payload

        # Malformed non-JSON output from LLM
        with patch(
            "ai.groq_client.requests.post",
            return_value=FakeResp(200, {"choices": [{"message": {"content": "Not valid JSON at all"}}]}),
        ):
            with self.assertRaises(GroqResponseError):
                client.structured_completion("sys", "usr", required_keys=["recommendations"])

        # Missing required keys in JSON output
        with patch(
            "ai.groq_client.requests.post",
            return_value=FakeResp(200, {"choices": [{"message": {"content": '{"wrong_key": 123}'}}]}),
        ):
            with self.assertRaises(GroqResponseError):
                client.structured_completion("sys", "usr", required_keys=["recommendations"])

        # Rate limit (429) handling
        with patch("ai.groq_client.requests.post", return_value=FakeResp(429, {})):
            with self.assertRaises(GroqUnavailableError):
                client.chat_completion([{"role": "user", "content": "hi"}])

    # HTTP handler & CORS smoke test (in-process handler + optional live TCP socket)
    def test_21_http_handler_and_cors_smoke_test(self) -> None:
        import io
        from unittest.mock import MagicMock

        handler_cls = make_handler_class(self.router)

        def invoke_handler(method: str, path: str, origin: str = "http://localhost:3000") -> tuple[str, dict]:
            req_bytes = (
                f"{method} {path} HTTP/1.1\r\nHost: localhost\r\n"
                f"Origin: {origin}\r\nConnection: close\r\n\r\n"
            ).encode("utf-8")
            captured = bytearray()
            mock_sock = MagicMock()
            mock_sock.makefile.return_value = io.BytesIO(req_bytes)
            mock_sock.sendall.side_effect = captured.extend
            handler_cls(mock_sock, ("127.0.0.1", 50000), MagicMock())
            raw_resp = captured.decode("utf-8")
            header_block, _, body_str = raw_resp.partition("\r\n\r\n")
            return header_block, json.loads(body_str) if body_str else {}

        hdrs_health, body_health = invoke_handler("GET", "/api/health")
        self.assertIn("200 OK", hdrs_health)
        self.assertIn("Access-Control-Allow-Origin: http://localhost:3000", hdrs_health)
        self.assertTrue(body_health["success"])

        hdrs_opt, _ = invoke_handler("OPTIONS", "/api/trips")
        self.assertIn("204 No Content", hdrs_opt)
        self.assertIn("Access-Control-Allow-Origin: http://localhost:3000", hdrs_opt)

        # Also verify live ThreadingHTTPServer TCP roundtrip when socket access is permitted
        try:
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                health = requests.get(
                    f"http://127.0.0.1:{port}/api/health",
                    headers={"Origin": "http://localhost:3000"},
                    timeout=5,
                )
                self.assertEqual(health.status_code, 200)
                self.assertEqual(health.headers.get("Access-Control-Allow-Origin"), "http://localhost:3000")
            finally:
                server.shutdown()
                server.server_close()
        except (OSError, requests.RequestException):
            pass

    def test_22_user_profile_security_limits_and_groq_json_success(self) -> None:
        token, _ = self._register_user("prof@example.com", "Profile User")
        # User profile GET & PUT
        prof = self._call("GET", "/api/user/profile", token=token)
        self.assertEqual(prof.status_code, 200)
        upd = self._call(
            "PUT",
            "/api/user/profile",
            {
                "home_city": "Pune",
                "preferences": {
                    "preferred_travel_style": "adventure",
                    "interests": ["trekking", "heritage"],
                },
            },
            token=token,
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.body["user"]["home_city"], "Pune")
        self.assertEqual(upd.body["preferences"]["preferred_travel_style"], "adventure")

        # Request size limit (413)
        oversized = b'{"x":"' + (b"a" * (self.settings.max_request_bytes + 10)) + b'"}'
        too_big = self.router.dispatch("POST", "/api/trips", {"Content-Type": "application/json"}, oversized)
        self.assertEqual(too_big.status_code, 413)

        # Valid Groq JSON fenced response parsing
        client = GroqClient(_build_test_settings(self.tmp_dir, groq_api_key="gsk_test_dummy_key"))

        class OkResp:
            status_code = 200
            headers = {}

            def json(self):
                return {
                    "model": "llama-3.3-70b-versatile",
                    "choices": [{"message": {"content": '```json\n{"executive_summary": "Verified JSON"}\n```'}}],
                }

        with patch("ai.groq_client.requests.post", return_value=OkResp()):
            parsed = client.structured_completion("sys", "usr", required_keys=["executive_summary"])
            self.assertEqual(parsed["executive_summary"], "Verified JSON")

    def test_23_ai_folder_edge_cases_and_bug_fixes(self) -> None:
        from typing import get_type_hints
        from ai.embeddings import EmbeddingService
        from ai.groq_client import _extract_json_object, _parse_retry_after
        from ai.rag_pipeline import chunk_text

        # 1. EmbeddingService annotations resolve cleanly (Any imported)
        hints = get_type_hints(EmbeddingService.__init__)
        self.assertIn("settings", hints)

        # 2. Groq JSON extraction with prose + code fence + trailing text, and HTTP-date Retry-After
        extracted = _extract_json_object('Sure! Here is the plan:\n```json\n{"ok": true}\n```\nHope this helps!')
        self.assertEqual(extracted, {"ok": True})
        self.assertGreaterEqual(_parse_retry_after("Wed, 07 Dec 2026 09:00:00 GMT"), 0.2)

        # Choice with message: null raises GroqResponseError instead of AttributeError
        client = GroqClient(_build_test_settings(self.tmp_dir, groq_api_key="gsk_test_dummy_key"))

        class NullMsgResp:
            status_code = 200
            headers = {}

            def json(self):
                return {"choices": [{"message": None}]}

        with patch("ai.groq_client.requests.post", return_value=NullMsgResp()):
            with self.assertRaises(GroqResponseError):
                client.chat_completion([{"role": "user", "content": "hi"}])

        # 3. Filtered vector search finds rare city across >40 chunks (Mussoorie)
        mussoorie_hits = self.ctx.rag_pipeline.retrieve(
            query="budget stay wifi", top_k=3, city="Mussoorie", category="accommodation"
        )
        self.assertFalse(mussoorie_hits["empty"])
        self.assertTrue(all("mussoorie" in r["city"].lower() for r in mussoorie_hits["results"]))

        # 4. Updating same knowledge doc replaces chunks instead of creating duplicates
        before = self.ctx.rag_pipeline.vector_store.size
        self.ctx.rag_pipeline.add_knowledge_document(
            title="Test Guide Replace", content="Initial guide text about Udaipur lakes.", persist_file=False
        )
        after_first = self.ctx.rag_pipeline.vector_store.size
        self.ctx.rag_pipeline.add_knowledge_document(
            title="Test Guide Replace", content="Updated guide text about Udaipur palaces.", persist_file=False
        )
        after_second = self.ctx.rag_pipeline.vector_store.size
        self.assertEqual(after_first, before + 1)
        self.assertEqual(after_second, after_first)

        # 5. chunk_text guards excessive overlap and retrieve clamps top_k <= 0
        chunks = chunk_text("A" * 200, chunk_size=100, overlap=150)
        self.assertGreaterEqual(len(chunks), 2)
        clamped = self.ctx.rag_pipeline.retrieve(query="Red Fort", top_k=0)
        self.assertFalse(clamped["empty"])
        self.assertEqual(len(clamped["results"]), 1)

    @patch("services.weather_service.requests.get", side_effect=requests.ConnectionError("offline"))
    @patch("services.news_service.requests.get", side_effect=requests.ConnectionError("offline"))
    def test_24_two_phase_core_rag_cache_and_no_duplicate_service_calls(self, _n, _w) -> None:
        token, _ = self._register_user("perf@example.com", "Perf User")
        prefs = {
            "starting_location": "Delhi",
            "destination": "Jaipur",
            "start_date": "2027-01-15",
            "end_date": "2027-01-17",
            "budget": 25000,
            "travelers": 2,
            "interests": ["Historical places"],
        }

        # 1. Phase 1 core endpoint returns essential destination, itinerary, and budget
        core_resp = self._call("POST", "/api/travel/generate/core", prefs, token=token)
        self.assertEqual(core_resp.status_code, 200, core_resp.body)
        core_data = core_resp.body["data"]
        self.assertEqual(core_data["phase"], "core")
        self.assertEqual(core_data["selected_destination"], "Jaipur")
        self.assertEqual(len(core_data["itinerary"]["days"]), 3)
        self.assertIn("total_estimated_budget", core_data["budget"])

        # 2. Dedicated route-exploration endpoint works independently
        route_exp = self._call("POST", "/api/travel/route-exploration", prefs, token=token)
        self.assertEqual(route_exp.status_code, 200, route_exp.body)
        self.assertIn("optional_stopovers", route_exp.body["data"])

        # 3. RAG retrieval cache prevents duplicate embedding calls for identical queries
        with patch.object(
            self.ctx.rag_pipeline.embeddings,
            "embed_query",
            wraps=self.ctx.rag_pipeline.embeddings.embed_query,
        ) as spy_embed:
            self.ctx.rag_pipeline.retrieve("Jaipur heritage monuments cache test", city="Jaipur", top_k=2)
            self.ctx.rag_pipeline.retrieve("Jaipur heritage monuments cache test", city="Jaipur", top_k=2)
            self.assertEqual(spy_embed.call_count, 1)

        # 4. Full Coordinator reuses transport & hotel service results once per trip
        with (
            patch.object(
                self.ctx.transport_service,
                "search_transport",
                wraps=self.ctx.transport_service.search_transport,
            ) as spy_trans,
            patch.object(
                self.ctx.hotel_service,
                "search_hotels",
                wraps=self.ctx.hotel_service.search_hotels,
            ) as spy_hotels,
        ):
            full_resp = self._call("POST", "/api/travel/generate", prefs, token=token)
            self.assertEqual(full_resp.status_code, 200)
            self.assertEqual(spy_trans.call_count, 1)
            self.assertEqual(spy_hotels.call_count, 1)

    def test_25_concurrent_db_access_and_optional_agent_crash_isolation(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        token, user_id = self._register_user("resilient@example.com", "Resilient User")

        # 1. Invalid query params & null top_k return clean 400 rather than 500
        bad_hist = self._call("GET", "/api/user/history?limit=notanumber", token=token)
        self.assertEqual(bad_hist.status_code, 400)
        null_topk = self._call("POST", "/api/rag/query", {"query": "Jaipur", "top_k": None}, token=token)
        self.assertEqual(null_topk.status_code, 200)

        # 2. Concurrent SQLite writes and reads across 8 threads must not fail with database is locked
        def worker(i: int) -> str:
            return self.ctx.history_service.record_event(
                user_id=user_id,
                action="concurrent_test",
                summary=f"Concurrent event {i}",
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(worker, range(24)))
        self.assertEqual(len(ids), 24)

        # 3. Optional agent exceptions must NOT crash Coordinator or SavedTripsService
        prefs = {
            "starting_location": "Delhi",
            "destination": "Jaipur",
            "start_date": "2027-01-15",
            "end_date": "2027-01-17",
            "budget": 25000,
            "travelers": 2,
            "save_plan": True,
            "trip_title": "Crash Isolated Trip",
        }
        with (
            patch.object(self.ctx.coordinator.climate_agent, "run", side_effect=RuntimeError("Weather crashed")),
            patch.object(self.ctx.coordinator.news_agent, "run", side_effect=RuntimeError("News crashed")),
            patch.object(self.ctx.coordinator.hotel_details_agent, "run", side_effect=RuntimeError("Hotels crashed")),
        ):
            res = self._call("POST", "/api/travel/generate", prefs, token=token)
            self.assertEqual(res.status_code, 200, res.body)
            plan = res.body["data"]
            self.assertEqual(plan["climate"]["status"], "failed")
            self.assertEqual(plan["news_impact"]["status"], "failed")
            self.assertEqual(plan["hotel_details"]["status"], "failed")
            self.assertEqual(plan["itinerary"]["status"], "completed")
            self.assertEqual(plan["budget"]["status"], "completed")
            self.assertIn("saved_trip_id", plan)

    def test_26_intelligent_budget_constraints_and_insufficiency_analysis(self) -> None:
        token, _ = self._register_user("budget@example.com", "Budget User")

        # 1. Realistic constrained scenario: Goa, 3 days, 2 travelers, ₹15,000 total group budget
        goa_15k = self._call(
            "POST",
            "/api/travel/generate/core",
            {
                "starting_location": "Mumbai",
                "destination": "Goa",
                "start_date": "2027-01-15",
                "end_date": "2027-01-17",
                "travelers": 2,
                "budget": 15000,
                "budget_scope": "group",
                "accommodation_category": "standard",
                "transport_preferences": ["flight"],  # expensive flight should optimize down to train/bus
            },
            token=token,
        )
        self.assertEqual(goa_15k.status_code, 200, goa_15k.body)
        budget = goa_15k.body["data"]["budget"]
        self.assertEqual(budget["budget_scope"], "group")
        self.assertEqual(budget["effective_group_budget"], 15000.0)
        self.assertTrue(budget["within_budget"], f"Expected <=15000, got {budget}")
        self.assertEqual(budget["status_label"], "Within budget")
        self.assertLessEqual(budget["total_group_cost"], 15000.0)
        self.assertGreaterEqual(budget["remaining_budget"], 0.0)
        self.assertAlmostEqual(budget["per_person_cost"] * 2, budget["total_group_cost"], delta=2.0)
        self.assertIn("mandatory_breakdown", budget)
        self.assertIn("optional_breakdown", budget)

        # 2. Per-person budget scope multiplies correctly by traveler count
        per_person_res = self._call(
            "POST",
            "/api/travel/budget",
            {
                "starting_location": "Mumbai",
                "destination": "Goa",
                "start_date": "2027-01-15",
                "end_date": "2027-01-17",
                "travelers": 2,
                "budget": 8000,
                "budget_scope": "per_person",
            },
            token=token,
        )
        self.assertEqual(per_person_res.status_code, 200)
        pp_budget = per_person_res.body["data"]
        self.assertEqual(pp_budget["budget_scope"], "per_person")
        self.assertEqual(pp_budget["effective_group_budget"], 16000.0)
        self.assertTrue(pp_budget["within_budget"])

        # 3. Unrealistic budget (₹2,000 for 4 travelers, 5 days) reports honest insufficiency without fabricating prices
        unrealistic = self._call(
            "POST",
            "/api/travel/budget",
            {
                "starting_location": "Delhi",
                "destination": "Goa",
                "start_date": "2027-01-15",
                "end_date": "2027-01-19",
                "travelers": 4,
                "budget": 2000,
                "budget_scope": "group",
            },
            token=token,
        )
        self.assertEqual(unrealistic.status_code, 200)
        bad_budget = unrealistic.body["data"]
        self.assertFalse(bad_budget["within_budget"])
        self.assertEqual(bad_budget["status_label"], "Exceeds budget")
        self.assertLess(bad_budget["remaining_budget"], 0)
        insuff = bad_budget["insufficiency_analysis"]
        self.assertIsNotNone(insuff)
        self.assertGreater(insuff["minimum_feasible_budget"], 2000)
        self.assertGreater(len(insuff["primary_cost_drivers"]), 0)
        self.assertGreater(len(insuff["practical_reductions"]), 0)

    def test_27_rentrip_integration_search_budget_and_no_honda_activa(self) -> None:
        from dataclasses import replace
        from unittest.mock import patch
        import requests
        from services.budget_service import BudgetService
        from services.rentals.rental_provider import RentalSearchQuery
        from services.rentals.rentrip_service import RenTripService

        token, _ = self._register_user("rentrip@example.com", "RenTrip Tester")

        # 1. Interactive rental search across all core categories
        for category in ("bike", "scooter", "car", "suv", "bicycle"):
            res = self._call(
                "POST",
                "/api/travel/rentals/search",
                {
                    "pickup_city": "Goa",
                    "pickup_location": "Panaji Bus Stand",
                    "pickup_datetime": "2027-02-10T09:00",
                    "return_datetime": "2027-02-12T18:00",
                    "vehicle_category": category,
                    "save_search": category == "bike",
                },
                token=token,
            )
            self.assertEqual(res.status_code, 200, res.body)
            data = res.body["data"]
            rt = data["rentrip"]
            self.assertEqual(rt["provider"], "RenTrip")
            self.assertEqual(rt["official_url"], "https://www.rentrip.in/")
            self.assertTrue(rt["city_supported"])
            self.assertFalse(rt["api_available"])
            self.assertEqual(rt["integration_mode"], "external_booking_redirect")
            self.assertEqual(data["verified_vehicles"], [])
            self.assertEqual(rt["vehicle_category"], category)
            self.assertEqual(rt["duration_days"], 3)
            raw_json = json.dumps(res.body).lower()
            self.assertNotIn("honda", raw_json)
            self.assertNotIn("activa", raw_json)

        # 2. Unsupported city check + redirect logging
        unsupported = self._call(
            "POST",
            "/api/travel/rentals/search",
            {
                "pickup_city": "AtlantisUnknown",
                "vehicle_category": "scooter",
                "log_redirect": True,
            },
            token=token,
        )
        self.assertEqual(unsupported.status_code, 200)
        self.assertFalse(unsupported.body["data"]["rentrip"]["city_supported"])
        self.assertIn("logged_search_id", unsupported.body["data"])

        # 3. History endpoint records both saved search and redirect log
        hist_res = self._call("GET", "/api/travel/rentals/history", token=token)
        self.assertEqual(hist_res.status_code, 200)
        self.assertGreaterEqual(len(hist_res.body["history"]), 2)
        modes = {row["integration_mode"] for row in hist_res.body["history"]}
        cities = {row["destination_city"] for row in hist_res.body["history"]}
        self.assertIn("external_booking_redirect", modes)
        self.assertIn("Goa", cities)
        self.assertIn("AtlantisUnknown", cities)

        # 4. Validation errors: missing pickup_city and return < pickup
        bad_city = self._call(
            "POST",
            "/api/travel/rentals/search",
            {"pickup_city": "   ", "vehicle_category": "bike"},
            token=token,
        )
        self.assertEqual(bad_city.status_code, 400)

        bad_dates = self._call(
            "POST",
            "/api/travel/rentals/search",
            {
                "pickup_city": "Manali",
                "pickup_datetime": "2027-02-15T10:00",
                "return_datetime": "2027-02-12T10:00",
            },
            token=token,
        )
        self.assertEqual(bad_dates.status_code, 400)

        # 5. Authorized partner API success & timeout fallback
        auth_settings = replace(
            self.settings,
            rentrip_api_key="demo-partner-key",
            rentrip_api_base_url="https://partner.rentrip.example/api",
        )
        rt_service = RenTripService(auth_settings)
        query = RentalSearchQuery(
            pickup_city="Jaipur",
            pickup_location="MI Road",
            pickup_datetime="2027-03-01T09:00",
            return_datetime="2027-03-03T09:00",
            duration_days=2,
            vehicle_category="bike",
        )

        class FakeResp:
            def __init__(self, status_code: int, payload: dict) -> None:
                self.status_code = status_code
                self._payload = payload

            def json(self) -> dict:
                return self._payload

        with patch(
            "services.rentals.rentrip_service.requests.get",
            return_value=FakeResp(
                200,
                {
                    "vehicles": [
                        {
                            "id": "rt-101",
                            "name": "Royal Enfield Classic 350",
                            "category": "bike",
                            "price_per_day": 1100,
                            "pickup_location": "MI Road Hub",
                            "availability_status": "Available",
                            "booking_url": "https://www.rentrip.in/",
                        }
                    ]
                },
            ),
        ):
            ok_result = rt_service.search_vehicles(query)
            self.assertTrue(ok_result["api_available"])
            self.assertEqual(ok_result["integration_mode"], "authorized_api")
            self.assertEqual(len(ok_result["vehicles"]), 1)
            self.assertTrue(ok_result["vehicles"][0]["is_verified"])
            self.assertEqual(ok_result["vehicles"][0]["daily_price_inr"], 1100.0)
            self.assertEqual(ok_result["vehicles"][0]["total_price_inr"], 2200.0)

        with patch("services.rentals.rentrip_service.requests.get", side_effect=requests.Timeout("timed out")):
            timeout_result = rt_service.search_vehicles(query)
            self.assertFalse(timeout_result["api_available"])
            self.assertEqual(timeout_result["status"], "api_error_fallback")
            self.assertEqual(timeout_result["integration_mode"], "external_booking_redirect")
            self.assertEqual(timeout_result["vehicles"], [])

        # 6. Budget service excludes unverified RenTrip redirect prices unless opted in, and computes verified daily+total cost
        budget_svc = BudgetService()
        unverified_options = [
            {
                "category": "scooter",
                "vehicle_type": "Gearless City Scooter",
                "estimated_daily_cost_inr": 450,
                "estimated_cost_inr": 1350,
                "duration_days": 3,
                "is_verified": False,
            }
        ]
        excluded_budget = budget_svc.calculate_and_optimize(
            {
                "destination": "Goa",
                "duration_days": 3,
                "travelers": 2,
                "budget": 15000,
                "include_vehicle_rental": False,
            },
            rental_options=unverified_options,
        )
        self.assertEqual(excluded_budget["optional_breakdown"]["vehicle_rental"]["amount"], 0.0)
        self.assertEqual(excluded_budget["optional_breakdown"]["vehicle_rental"]["daily_cost"], 0.0)

        verified_budget = budget_svc.calculate_and_optimize(
            {
                "destination": "Goa",
                "duration_days": 3,
                "travelers": 2,
                "budget": 15000,
                "include_vehicle_rental": True,
                "rental_duration_days": 3,
            },
            rental_options=[
                {
                    "provider": "RenTrip",
                    "category": "bike",
                    "vehicle_name": "Cruiser Bike",
                    "daily_price_inr": 900,
                    "total_price_inr": 2700,
                    "duration_days": 3,
                    "is_verified": True,
                }
            ],
        )
        vr_break = verified_budget["optional_breakdown"]["vehicle_rental"]
        self.assertEqual(vr_break["daily_cost"], 900.0)
        self.assertEqual(vr_break["duration_days"], 3)
        self.assertEqual(vr_break["amount"], 2700.0)
        self.assertEqual(vr_break["price_status"], "verified")
        self.assertTrue(vr_break["included"])

    def test_28_production_cookie_samesite_and_cors_normalization(self) -> None:
        import os
        from unittest.mock import patch
        from config import Settings
        from security import build_clear_cookie, build_session_cookie

        cookie_cross = build_session_cookie("travel_session", "tok123", 3600, secure=False, same_site="None")
        self.assertIn("SameSite=None", cookie_cross)
        self.assertIn("Secure", cookie_cross)
        self.assertIn("HttpOnly", cookie_cross)

        clear_cross = build_clear_cookie("travel_session", secure=False, same_site="None")
        self.assertIn("Max-Age=0", clear_cross)
        self.assertIn("SameSite=None", clear_cross)
        self.assertIn("Secure", clear_cross)

        cookie_local = build_session_cookie("travel_session", "tok123", 3600, secure=False, same_site="Lax")
        self.assertIn("SameSite=Lax", cookie_local)
        self.assertNotIn("Secure", cookie_local)

        with patch.dict(
            os.environ,
            {
                "RENDER": "true",
                "CORS_ALLOWED_ORIGINS": "https://pathfinder.vercel.app/, http://localhost:5173/",
                "COOKIE_SECURE": "true",
            },
            clear=False,
        ):
            os.environ.pop("HOST", None)
            os.environ.pop("COOKIE_SAMESITE", None)
            prod_settings = Settings()
            self.assertEqual(prod_settings.host, "0.0.0.0")
            self.assertEqual(prod_settings.cookie_samesite, "None")
            self.assertEqual(
                prod_settings.cors_allowed_origins,
                ["https://pathfinder.vercel.app", "http://localhost:5173"],
            )

    def test_29_auth_email_case_in_place_sync_and_pg_adapter(self) -> None:
        from database import SCHEMA_PATH, _sqlite_schema_to_postgres, _translate_qmark_to_percent
        from validators import validate_email

        # 1. Email validation & normalization (including whitespace, mixed case, and apostrophe)
        self.assertEqual(validate_email("  O'Connor.Test+1@Example.COM "), "o'connor.test+1@example.com")

        # 2. Clear login errors & case-insensitive sign-in
        unknown = self._call(
            "POST",
            "/api/auth/login",
            {"email": "missing.user@example.com", "password": "StrongPass!123"},
        )
        self.assertEqual(unknown.status_code, 401)
        self.assertIn("No account found", unknown.body["error"])

        token, _ = self._register_user("MixedCase.User@Example.COM", "Mixed Case")
        wrong_pw = self._call(
            "POST",
            "/api/auth/login",
            {"email": "mixedcase.user@example.com", "password": "WrongPassword!1"},
        )
        self.assertEqual(wrong_pw.status_code, 401)
        self.assertIn("Incorrect password", wrong_pw.body["error"])

        ok_login = self._call(
            "POST",
            "/api/auth/login",
            {"email": "  MIXEDCASE.USER@example.com ", "password": "StrongPass!123"},
        )
        self.assertEqual(ok_login.status_code, 200)
        bearer_token = ok_login.body["session"]["session_token"]

        # 3. Core plan save + sync_in_place enriches v1 without creating v2
        core_res = self._call(
            "POST",
            "/api/travel/generate/core",
            {
                "starting_location": "Delhi",
                "destination": "Jaipur",
                "start_date": "2027-04-10",
                "end_date": "2027-04-12",
                "budget": 20000,
                "travelers": 2,
                "save_plan": True,
                "trip_title": "Sync Test Trip",
            },
            token=bearer_token,
        )
        self.assertEqual(core_res.status_code, 200, core_res.body)
        core_plan = core_res.body["data"]
        trip_id = core_plan["saved_trip_id"]

        enriched_plan = {
            **core_plan,
            "transportation": {
                "options": [
                    {
                        "mode": "train",
                        "provider": "Indian Railways",
                        "departure_location": "Delhi",
                        "arrival_location": "Jaipur",
                        "estimated_price_inr": 900,
                        "availability_status": "estimated",
                    }
                ]
            },
            "accommodation": {
                "recommendations": [
                    {
                        "name": "Pink City Heritage Stay",
                        "category": "standard",
                        "price_per_night_inr": 2500,
                    }
                ]
            },
        }
        sync_res = self._call(
            "PUT",
            f"/api/trips/{trip_id}",
            {
                "preferences": core_plan["preferences"],
                "plan": enriched_plan,
                "sync_in_place": True,
            },
            token=bearer_token,
        )
        self.assertEqual(sync_res.status_code, 200, sync_res.body)
        self.assertEqual(sync_res.body["trip"]["current_version_number"], 1)
        self.assertEqual(len(sync_res.body["normalized_details"]["transportations"]), 1)
        self.assertEqual(len(sync_res.body["normalized_details"]["accommodations"]), 1)

        versions_res = self._call("GET", f"/api/trips/{trip_id}/versions", token=bearer_token)
        self.assertEqual(versions_res.status_code, 200)
        self.assertEqual(len(versions_res.body["versions"]), 1)

        # 4. Health reports database_backend & PostgreSQL SQL adapter translates cleanly
        health = self._call("GET", "/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.body["database_backend"], "sqlite")

        self.assertEqual(
            _translate_qmark_to_percent("SELECT * FROM Users WHERE email = ? AND note = '?'"),
            "SELECT * FROM Users WHERE email = %s AND note = '?'",
        )
        pg_stmts = _sqlite_schema_to_postgres(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS Users" in s for s in pg_stmts))
        self.assertFalse(any("PRAGMA" in s.upper() for s in pg_stmts))
        self.assertFalse(any("COLLATE NOCASE" in s.upper() for s in pg_stmts))
        self.assertTrue(any("idx_users_email_lower" in s for s in pg_stmts))


if __name__ == "__main__":
    unittest.main()
