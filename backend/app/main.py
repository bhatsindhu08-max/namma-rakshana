"""FastAPI application entry point."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from app.api.routes import router as api_router  # noqa: E402
from app.api.incidents import media_router, notifications_router, router as incidents_router, webhook_router
from app.db.database import initialize_database


def _development_origins() -> list[str]:
    """Return explicit local frontend origins, configurable per developer."""
    configured = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173,http://127.0.0.1:5174",
    )
    origins = [origin.strip() for origin in configured.split(",") if origin.strip()]
    for origin in origins:
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.hostname not in {"localhost", "127.0.0.1"}
            or parsed.path
            or parsed.query
            or parsed.fragment
            or origin == "*"
        ):
            raise ValueError(
                "CORS_ORIGINS may contain only explicit local development origins"
            )
    return origins


app = FastAPI(
    title="Namma Rakshane API",
    description="Prototype backend for emergency incident reporting.",
    version="0.1.0",
)


class RequestBodyLimitMiddleware:
    """Reject HTTP request bodies larger than the configured byte limit."""

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        path = scope.get("path", "")
        max_bytes = (
            8 * 1024 * 1024 + 256 * 1024
            if path in {
                "/api/v1/incidents/with-photo",
                "/api/v1/incidents/analyze-photo",
            }
            else self.max_bytes
        )
        content_length = headers.get(b"content-length")
        if content_length:
            try:
                if int(content_length) > max_bytes:
                    response = JSONResponse(
                        {"detail": "Request body too large"}, status_code=413
                    )
                    await response(scope, receive, send)
                    return
            except ValueError:
                pass

        buffered_messages = []
        body_size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body_size += len(message.get("body", b""))
            if body_size > max_bytes:
                response = JSONResponse(
                    {"detail": "Request body too large"}, status_code=413
                )
                await response(scope, receive, send)
                return
            buffered_messages.append(message)
            if not message.get("more_body", False):
                break

        messages = iter(buffered_messages)

        async def replay_receive():
            try:
                return next(messages)
            except StopIteration:
                return await receive()

        await self.app(scope, replay_receive, send)


class SyntheticDemoOnlyMiddleware:
    """Reject incident submissions in the isolated, read-only phone demo."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            os.getenv("SYNTHETIC_DEMO_ONLY", "false").strip().lower() == "true"
            and scope.get("type") == "http"
            and scope.get("method") == "POST"
            and scope.get("path", "").startswith("/api/v1/incidents")
        ):
            response = JSONResponse(
                {"detail": "This isolated demo accepts synthetic sample data only."},
                status_code=403,
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _max_request_body_bytes() -> int:
    value = int(os.getenv("MAX_REQUEST_BODY_BYTES", "1048576"))
    if value <= 0:
        raise ValueError("MAX_REQUEST_BODY_BYTES must be greater than zero")
    return value

app.add_middleware(
    CORSMiddleware,
    allow_origins=_development_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)
app.add_middleware(
    RequestBodyLimitMiddleware,
    max_bytes=_max_request_body_bytes(),
)
app.add_middleware(SyntheticDemoOnlyMiddleware)

app.include_router(api_router, prefix="/api/v1")
initialize_database()
app.include_router(incidents_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(webhook_router, prefix="/api/v1")
app.include_router(media_router, prefix="/api/v1")

