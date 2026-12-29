"""PPA insights service: shows a user what the AI assistant did with their own questions.

    AI service --POST /internal/traces (service key)--> [memory, per user] --GET /v1/traces--> browser
                                              AI service <--GET /v1/usage/history-- GET /v1/usage --> browser

It has no database and no AI key, and it can change nothing in PPA. If it is down, the
assistant keeps working.

Run locally from the insights_service folder:
    .venv\\Scripts\\python -m uvicorn app.main:create_app --factory --port 8002 --no-access-log
"""

import hmac
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError

from .auth import AuthUnavailable, FlaskAuth, NotLoggedIn
from .config import Settings
from .store import TraceStore
from .summary import summarise

log = logging.getLogger("ppa_insights")

MIN_KEY_CHARS = 32
LOGIN_MESSAGE = "Please log in to continue."
UNAVAILABLE_MESSAGE = "AI Insights is temporarily unavailable. Please try again later."


class TraceIn(BaseModel):
    user_id: int
    request_id: str = Field(..., pattern=r"^[A-Za-z0-9-]{1,64}$")
    created_at: datetime
    trace: dict


def bearer(request: Request) -> str:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, LOGIN_MESSAGE)
    return token.strip()


async def current_user(request: Request, token: str = Depends(bearer)) -> int:
    try:
        return await request.app.state.auth.user_id(token)
    except NotLoggedIn:
        raise HTTPException(401, LOGIN_MESSAGE) from None
    except AuthUnavailable:
        raise HTTPException(503, UNAVAILABLE_MESSAGE) from None


def require_service_key(request: Request) -> None:
    key = request.app.state.settings.service_key
    expected = key.get_secret_value() if key else ""
    given = request.headers.get("X-Service-Key", "")
    if len(expected) < MIN_KEY_CHARS or not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(401, "Not allowed.")


async def read_capped(request: Request, limit: int) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(413, "Trace too large.")
    return bytes(body)


def brief(entry: dict) -> dict:
    t = entry["trace"]
    return {"request_id": entry["request_id"], "created_at": entry["created_at"],
            "model_calls": len(t.get("trips") or []),
            **{k: t.get(k) for k in ("question", "mode", "outcome", "input_tokens", "output_tokens", "latency_ms")}}


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """`transport` lets tests stand in for Flask and the AI service."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(transport=transport) as client:
            app.state.http = client
            app.state.auth = FlaskAuth(settings.flask_api_url, client, cache_seconds=settings.auth_cache_seconds,
                                       timeout=settings.upstream_timeout_seconds)
            yield

    app = FastAPI(title="PPA Insights Service", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.store = TraceStore(per_user=settings.traces_per_user, max_users=settings.max_users,
                                 ttl_seconds=settings.trace_ttl_seconds)
    # No cookies: the login is the Authorization header, as for the other two services.
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_methods=["GET", "DELETE"],
                       allow_headers=["Authorization"], allow_credentials=False, max_age=600)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": exc.detail}, exc.status_code)   # same shape as Flask

    @app.middleware("http")
    async def never_cache(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"   # personal data
        return response

    @app.get("/health/live")
    async def live() -> dict:
        return {"status": "ok"}

    @app.post("/internal/traces", status_code=202, dependencies=[Depends(require_service_key)])
    async def receive(request: Request) -> dict:
        body = await read_capped(request, settings.max_trace_bytes)
        try:
            item = TraceIn.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Invalid trace.") from None
        app.state.store.add(item.user_id, {"request_id": item.request_id, "trace": item.trace,
                                           "created_at": item.created_at.isoformat()})
        return {"status": "accepted"}

    @app.get("/v1/traces")
    async def traces(user_id: int = Depends(current_user)) -> list[dict]:
        return [brief(e) for e in app.state.store.list(user_id)]

    @app.get("/v1/traces/{request_id}")
    async def trace(request_id: str, user_id: int = Depends(current_user)) -> dict:
        entry = app.state.store.get(user_id, request_id)
        if entry is None:   # also the answer for someone else's trace
            raise HTTPException(404, "This question is no longer available.")
        return entry

    @app.delete("/v1/traces", status_code=204)
    async def clear(user_id: int = Depends(current_user)) -> Response:
        app.state.store.clear(user_id)
        return Response(status_code=204)

    @app.get("/v1/usage")
    async def usage(days: int = Query(14, ge=1, le=90), token: str = Depends(bearer),
                    user_id: int = Depends(current_user)) -> dict:
        """The AI service owns the usage data and checks the same login itself."""
        async def ask(path: str, **params):
            r = await app.state.http.get(settings.ai_api_url.rstrip("/") + path, params=params, timeout=settings.upstream_timeout_seconds,
                                         headers={"Authorization": f"Bearer {token}"})
            r.raise_for_status()
            return r.json()

        try:
            return {**summarise(await ask("/v1/usage/history", days=days), days), "today": await ask("/v1/usage")}
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            log.warning("Could not read usage from the AI service (%s)", type(exc).__name__)
            raise HTTPException(503, "The AI service is not reachable right now.") from None

    return app
