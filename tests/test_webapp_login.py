import logging
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import pytest
from joserfc.errors import JoseError
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker
from authlib.integrations.base_client import OAuthError
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from uvicorn.logging import AccessFormatter

from meeting.db.tables import people
from meeting.webapp.server import create_app
from meeting.webapp import deps
from tests.webapp_client import make_client, prod_settings


@pytest.mark.parametrize("path", ["/oauth2callback", "/api/digests"])
def test_access_log_omits_query(path):
    logger = logging.getLogger("uvicorn.access")
    make_client(sessionmaker(), None)
    filters = logger.filters.copy()
    make_client(sessionmaker(), None)
    assert logger.filters == filters

    args = ("127.0.0.1:1234", "GET", f"{path}?code=secret&state=nonce", "1.1", 302)
    record = logger.makeRecord(logger.name, logging.INFO, __file__, 0, '%s - "%s %s HTTP/%s" %d', args, None)
    assert logger.filter(record)
    formatter = AccessFormatter("%(request_line)s %(status_code)s", use_colors=False)
    assert formatter.format(record) == f"GET {path} HTTP/1.1 302 Found"


def test_me_requires_login(sessions):
    r = make_client(sessions, None).get("/api/me")
    assert r.status_code == 401
    assert r.headers["cache-control"] == "no-store"


def test_dev_login_reports_role(sessions):
    r = make_client(sessions, "boss@x.com", admin_emails=frozenset({"boss@x.com"})).get("/api/me")
    assert r.json() == {"email": "boss@x.com", "role": "admin", "can_logout": False}
    assert r.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_unknown_person_has_no_role(sessions, monkeypatch):
    monkeypatch.setenv("MEETING_ADMIN_EMAILS", '["new@x.com"]')
    assert not prod_settings().admin_emails
    assert make_client(sessions, "new@x.com").get("/api/me").json()["role"] == "none"


def test_commit_failure_withholds_response(sessions):
    app = make_client(sessions, "user@x.com").app

    @event.listens_for(sessions, "before_commit")
    def fail_commit(session):
        raise RuntimeError("commit failed")

    r = TestClient(app, raise_server_exceptions=False).get("/api/me")
    assert r.status_code == 500
    assert "user@x.com" not in r.text


def test_role_changes_apply_on_next_request(sessions):
    c = make_client(sessions, "user@x.com")
    c.app.get("/viewer", dependencies=[Depends(deps.require_viewer)])(lambda: True)
    c.app.get("/admin", dependencies=[Depends(deps.require_admin_user)])(lambda: True)
    with sessions.begin() as db:
        db.execute(people.insert().values(email="user@x.com", name="user", role="admin"))
    assert c.get("/admin").status_code == 200
    with sessions.begin() as db:
        db.execute(people.update().values(role="viewer"))
    assert c.get("/admin").status_code == 403
    assert c.get("/viewer").status_code == 200
    with sessions.begin() as db:
        db.execute(people.update().values(is_active=False))
    assert c.get("/viewer").status_code == 403


def test_write_without_header_is_rejected():
    c = make_client(sessionmaker(), "boss@x.com")
    del c.headers["X-Meeting-Request"]
    assert c.post("/api/logout").status_code == 403
    assert c.post("/api/logout", headers={"X-Meeting-Request": "0"}).status_code == 403


def test_server_error_keeps_security_headers(tmp_path):
    (tmp_path / "index.html").touch()
    (tmp_path / "assets").mkdir()
    app = create_app(prod_settings(), sessionmaker(), frontend_dir=tmp_path)

    @app.get("/api/error")
    def error():
        raise RuntimeError("internal")

    r = TestClient(app, raise_server_exceptions=False).get("/api/error")
    assert r.status_code == 500
    assert r.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_health_and_disabled_docs(tmp_path):
    from meeting.config import Settings

    c = TestClient(create_app(Settings(_env_file=None, env="dev", db_host="mysql"), sessionmaker(), frontend_dir=tmp_path))
    r = c.get("/api/health")
    assert r.json() == {"ok": True}
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "same-origin"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code == 404


@pytest.mark.parametrize("missing", ["slack_client_id", "slack_client_secret", "session_secret",
                                     "public_url", "slack_team_id"])
def test_prod_refuses_to_start_without_login_settings(missing):
    with pytest.raises(ValueError, match=f"MEETING_{missing.upper()}"):
        create_app(prod_settings(**{missing: ""}), sessionmaker())


def test_short_session_secret_is_rejected():
    with pytest.raises(ValueError, match="MEETING_SESSION_SECRET"):
        create_app(prod_settings(session_secret="s" * 31), sessionmaker())


@pytest.fixture
def authlib_client(sessions, monkeypatch, tmp_path):
    (tmp_path / "index.html").touch()
    (tmp_path / "assets").mkdir()
    app = create_app(prod_settings(), sessions, frontend_dir=tmp_path)

    async def metadata():
        return {"authorization_endpoint": "https://example.org/authorize"}

    async def fetch(**kwargs):
        return {"userinfo": {"email": "User@x.com", "email_verified": True,
                             "https://slack.com/team_id": "T123"}}

    monkeypatch.setattr(app.state.slack, "load_server_metadata", metadata)
    monkeypatch.setattr(app.state.slack, "fetch_access_token", fetch)
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


@pytest.fixture
def client(authlib_client, monkeypatch):
    async def token(request):
        if "error" in request.query_params:
            raise OAuthError(error="access_denied")
        return {"userinfo": {"email": "User@x.com", "email_verified": True,
                             "https://slack.com/team_id": request.query_params.get("team", "T123")}}

    monkeypatch.setattr(authlib_client.app.state.slack, "authorize_access_token", token)
    return authlib_client


@pytest.mark.parametrize("query", ["code=x&state=unknown", "error=access_denied"])
@pytest.mark.parametrize("logged_in", [True, False])
def test_invalid_callback_preserves_session(authlib_client, query, logged_in):
    c = authlib_client
    if logged_in:
        state = parse_qs(urlsplit(c.get("/login").headers["location"]).query)["state"][0]
        assert c.get(f"/oauth2callback?code=x&state={state}").headers["location"] == "/"
    assert c.get(f"/oauth2callback?{query}").headers["location"] == "/?login_error=failed"
    assert c.get("/api/me").status_code == (200 if logged_in else 401)


def test_login_preserves_session_until_successful_callback(authlib_client):
    c = authlib_client

    @c.app.get("/api/test-session")
    def session(request: Request):
        return dict(request.session)

    @c.app.get("/api/test-seed")
    def seed(request: Request):
        import time
        request.session.update(email="old@x.com", at=int(time.time()), old=True)

    c.get("/api/test-seed")
    c.get("/login")
    state = parse_qs(urlsplit(c.get("/login").headers["location"]).query)["state"][0]
    assert c.get("/api/me").json()["email"] == "old@x.com"
    assert c.get(f"/oauth2callback?code=x&state={state}").headers["location"] == "/"
    assert set(c.get("/api/test-session").json()) == {"email", "at"}
    assert c.get("/api/me").json()["email"] == "user@x.com"


def test_callback_logs_in_company_user(client):
    r = client.get("/oauth2callback")
    assert r.is_redirect and r.headers["location"] == "/"
    for flag in ("httponly", "secure", "samesite=lax"):
        assert flag in r.headers["set-cookie"].lower()
    assert client.get("/api/me").json() == {"email": "user@x.com", "role": "none", "can_logout": True}


def test_callback_rejects_other_workspace(client):
    client.get("/oauth2callback")
    assert client.get("/oauth2callback?team=T999").headers["location"] == "/?login_error=workspace"
    assert client.get("/api/me").status_code == 401


def test_callback_failure_returns_to_login(client):
    assert client.get("/oauth2callback?error=1").headers["location"] == "/?login_error=failed"
    assert client.get("/api/me").status_code == 401


@pytest.mark.parametrize("path,method", [
    ("/login", "load_server_metadata"),
    ("/oauth2callback", "authorize_access_token"),
])
@pytest.mark.parametrize("error", [httpx.ConnectError, httpx2.ConnectError, JoseError])
def test_slack_failure_returns_to_login(client, monkeypatch, path, method, error):
    client.get("/oauth2callback")

    async def fail(*args, **kwargs):
        raise error("failed")

    monkeypatch.setattr(client.app.state.slack, method, fail)
    r = client.get(path)
    assert r.is_redirect and r.headers["location"] == "/?login_error=failed"
    assert client.get("/api/me").status_code == 200


@pytest.mark.parametrize("claims", [{"email_verified": False, "email": "user@x.com"},
                                    {"email_verified": True}])
def test_callback_rejects_unverified_or_missing_email(client, monkeypatch, claims):
    client.get("/oauth2callback")

    async def token(request):
        return {"userinfo": {"https://slack.com/team_id": "T123", **claims}}

    monkeypatch.setattr(client.app.state.slack, "authorize_access_token", token)
    r = client.get("/oauth2callback")
    assert r.is_redirect and r.headers["location"].startswith("/?login_error=")
    assert client.get("/api/me").status_code == 401


def test_session_expires_after_12_hours(client, monkeypatch):
    now = 1700000000
    monkeypatch.setattr("time.time", lambda: now)
    client.get("/oauth2callback")
    now += 12 * 3600 - 1
    assert client.get("/api/me").status_code == 200
    now += 1
    assert client.get("/api/me").status_code == 401


def test_logout_clears_session(client):
    client.get("/oauth2callback")
    assert client.post("/api/logout", headers={"X-Meeting-Request": "1"}).is_success
    assert client.get("/api/me").status_code == 401


def test_redirect_uri_uses_public_url(authlib_client):
    query = parse_qs(urlsplit(authlib_client.get("/login").headers["location"]).query)
    assert query["redirect_uri"] == ["https://example.org/oauth2callback"]
    assert query["scope"] == ["openid profile email"]
