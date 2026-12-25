"""조회 화면용 FastAPI 서버."""
import logging
import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.exception_handlers import http_exception_handler
from sqlalchemy.orm import sessionmaker
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from meeting.config import Settings, get_settings
from meeting.db.engine import make_engine, session_factory
from meeting.webapp import admin_api, deps, login, viewer_api

ROOT = Path(__file__).resolve().parents[3]


def _check_login_settings(settings: Settings) -> None:
    for name in ("slack_client_id", "slack_client_secret", "session_secret", "public_url", "slack_team_id"):
        if not getattr(settings, name).strip():
            raise ValueError(f"MEETING_{name.upper()}을 설정하세요")
    if len(settings.session_secret) < 32:
        raise ValueError("MEETING_SESSION_SECRET은 32자 이상이어야 합니다")


def _strip_access_query(record: logging.LogRecord) -> bool:
    args = record.args
    if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str) and "?" in args[2]:
        record.args = (*args[:2], args[2].partition("?")[0], *args[3:])
    return True


def _is_api_path(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def _security_headers(request: Request, response: Response) -> Response:
    if _is_api_path(request.url.path):
        response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


def _head_requests(app: ASGIApp) -> ASGIApp:
    async def dispatch(scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http" or scope["method"] != "HEAD":
            return await app(scope, receive, send)

        async def send_headers(message: Message):
            if message["type"] == "http.response.body":
                message = {**message, "body": b""}
            await send(message)

        if not _is_api_path(scope["path"]):
            # Uvicorn도 원본 scope의 메서드로 HEAD 응답을 판별한다.
            scope = {**scope, "method": "GET"}
        await app(scope, receive, send_headers)

    return dispatch


def create_app(
    settings: Settings | None = None,
    sessions: sessionmaker | None = None,
    frontend_dir: Path = ROOT / "frontend" / "dist",
) -> FastAPI:
    settings = settings or get_settings()
    index = frontend_dir / "index.html"
    if settings.env == "prod":
        _check_login_settings(settings)
        if not index.is_file():
            raise ValueError(f"{index} 파일이 없습니다. 화면을 먼저 빌드하세요.")

    logging.getLogger("uvicorn.access").addFilter(_strip_access_query)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.sessions = sessions or session_factory(make_engine(settings.database_url))
    app.state.slack = login.slack_client(settings)
    app.add_middleware(SessionMiddleware, secret_key=settings.session_secret or secrets.token_urlsafe(32),
                       max_age=deps.SESSION_SECONDS, https_only=settings.env == "prod", same_site="lax")

    @app.middleware("http")
    async def secure_response(request: Request, call_next):
        return _security_headers(request, await call_next(request))

    app.add_middleware(_head_requests)

    # 처리되지 않은 예외의 응답은 미들웨어 밖에서 만들어진다.
    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception):
        return _security_headers(request, JSONResponse({"detail": "Internal Server Error"}, status_code=500))

    app.include_router(login.router)

    api = APIRouter(prefix="/api", dependencies=[Depends(deps.require_request_header)])

    @api.api_route("/health", methods=["GET", "HEAD"])
    def health():
        return {"ok": True}

    api.include_router(login.api)
    api.include_router(viewer_api.router)
    api.include_router(admin_api.router)
    app.include_router(api)
    if index.is_file():
        app.mount("/assets", StaticFiles(directory=frontend_dir / "assets"))

        @app.exception_handler(404)
        async def frontend(request: Request, exc):
            if (request.method == "GET" and "endpoint" not in request.scope
                    and request.url.path.split("/", 2)[1] not in {"api", "assets"}):
                return FileResponse(index, headers={"Cache-Control": "no-cache"})
            return await http_exception_handler(request, exc)

    return app
