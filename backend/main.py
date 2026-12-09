
"""HTTP server entry point built on Python standard library http.server."""

from __future__ import annotations

import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Type

from api_router import APIRouter, ApplicationContext, HTTPResponse
from config import configure_logging, get_settings


def make_handler_class(router: APIRouter) -> Type[BaseHTTPRequestHandler]:
    """Create a BaseHTTPRequestHandler subclass bound to the given APIRouter."""

    settings = router.ctx.settings
    logger = logging.getLogger("travel_planner.http")

    class TravelPlannerHTTPHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 60

        def log_message(self, format: str, *args: object) -> None:
            logger.info("%s - %s", self.client_address[0], format % args)

        def _cors_origin(self) -> str | None:
            origin = self.headers.get("Origin", "").strip()
            if origin and origin in settings.cors_allowed_origins:
                return origin
            return None

        def _send_json(self, resp: HTTPResponse) -> None:
            try:
                payload = json.dumps(
                    resp.body,
                    ensure_ascii=False,
                    default=str
                ).encode("utf-8")
            except Exception:
                logger.exception("Failed to serialize JSON response")
                payload = (
                    b'{"success":false,'
                    b'"error":"Internal response serialization error."}'
                )
                resp = HTTPResponse(
                    500,
                    {
                        "success": False,
                        "error": "Internal response serialization error."
                    }
                )

            try:
                self.send_response(resp.status_code)
                self.send_header(
                    "Content-Type",
                    "application/json; charset=utf-8"
                )
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Cache-Control", "no-store")

                cors_origin = self._cors_origin()

                if cors_origin:
                    self.send_header(
                        "Access-Control-Allow-Origin",
                        cors_origin
                    )
                    self.send_header(
                        "Access-Control-Allow-Credentials",
                        "true"
                    )
                    self.send_header(
                        "Access-Control-Allow-Headers",
                        "Content-Type, Authorization"
                    )
                    self.send_header(
                        "Access-Control-Allow-Methods",
                        "GET, POST, PUT, DELETE, OPTIONS"
                    )
                    self.send_header("Vary", "Origin")

                if resp.headers:
                    for k, v in resp.headers.items():
                        self.send_header(k, v)

                self.end_headers()

                if self.command != "HEAD":
                    self.wfile.write(payload)

            except (
                BrokenPipeError,
                ConnectionResetError,
                ConnectionAbortedError,
                OSError
            ):
                self.close_connection = True

        def do_OPTIONS(self) -> None:
            try:
                cors_origin = self._cors_origin()
                self.send_response(204)

                if cors_origin:
                    self.send_header(
                        "Access-Control-Allow-Origin",
                        cors_origin
                    )
                    self.send_header(
                        "Access-Control-Allow-Credentials",
                        "true"
                    )
                    self.send_header(
                        "Access-Control-Allow-Headers",
                        "Content-Type, Authorization"
                    )
                    self.send_header(
                        "Access-Control-Allow-Methods",
                        "GET, POST, PUT, DELETE, OPTIONS"
                    )
                    self.send_header("Vary", "Origin")

                self.send_header("Content-Length", "0")
                self.end_headers()

            except (
                BrokenPipeError,
                ConnectionResetError,
                ConnectionAbortedError,
                OSError
            ):
                self.close_connection = True

        def _handle(self, method: str) -> None:
            try:
                content_length = int(
                    self.headers.get("Content-Length", "0") or "0"
                )
            except ValueError:
                self._send_json(
                    HTTPResponse(
                        400,
                        {
                            "success": False,
                            "error": "Invalid Content-Length."
                        }
                    )
                )
                return

            if content_length < 0:
                self._send_json(
                    HTTPResponse(
                        400,
                        {
                            "success": False,
                            "error": "Invalid Content-Length."
                        }
                    )
                )
                return

            if content_length > settings.max_request_bytes:
                self._send_json(
                    HTTPResponse(
                        413,
                        {
                            "success": False,
                            "error": "Request body exceeds size limit."
                        }
                    )
                )
                return

            try:
                raw_body = (
                    self.rfile.read(content_length)
                    if content_length > 0
                    else b""
                )
            except (OSError, TimeoutError):
                self.close_connection = True
                return

            hdrs = {
                k: v for k, v in self.headers.items()
            }

            resp = router.dispatch(
                method=method,
                raw_path=self.path,
                headers=hdrs,
                raw_body=raw_body,
                client_ip=self.client_address[0],
            )

            self._send_json(resp)

        def do_GET(self) -> None:
            self._handle("GET")

        def do_POST(self) -> None:
            self._handle("POST")

        def do_PUT(self) -> None:
            self._handle("PUT")

        def do_DELETE(self) -> None:
            self._handle("DELETE")

    return TravelPlannerHTTPHandler


def create_server(
    host: str | None = None,
    port: int | None = None
) -> ThreadingHTTPServer:
    """Instantiate the ThreadingHTTPServer with full application context."""

    settings = get_settings()
    ctx = ApplicationContext(settings)
    router = APIRouter(ctx)
    handler_cls = make_handler_class(router)

    server = ThreadingHTTPServer(
        (
            host or settings.host,
            port if port is not None else settings.port
        ),
        handler_cls
    )

    server.daemon_threads = True
    return server


def main() -> None:
    """Start the Agentic AI Travel Planner HTTP server."""

    settings = get_settings()
    logger = configure_logging(settings.log_level)

    # Cloud platforms provide the PORT environment variable.
    # Bind to 0.0.0.0 so the server is externally accessible.
    host = "0.0.0.0"
    port = int(os.environ.get("PORT", settings.port))

    server = create_server(host=host, port=port)

    logger.info(
        "Travel Planner backend listening on http://%s:%d "
        "(Groq=%s, Embeddings=%s)",
        host,
        port,
        "configured" if settings.groq_api_key else "unconfigured",
        settings.embedding_backend,
    )

    try:
        server.serve_forever()

    except KeyboardInterrupt:
        logger.info("Shutting down Travel Planner backend...")

    finally:
        server.server_close()


if __name__ == "__main__":
    main()
