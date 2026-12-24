"""Slack OpenID Connect 로그인과 세션 관리."""
import time

import httpx
from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from meeting.auth import login_email, oidc_identity_ok
from meeting.config import Settings
from meeting.webapp.deps import User, current_user

try:
    from joserfc.errors import JoseError
except ImportError:
    from authlib.jose.errors import JoseError

# Authlib는 httpx2가 설치돼 있으면 우선 사용한다.
LOGIN_ERRORS = (OAuthError, httpx.HTTPError, JoseError)
try:
    import httpx2
except ImportError:
    pass
else:
    LOGIN_ERRORS += (httpx2.HTTPError,)

router = APIRouter()
api = APIRouter()


def slack_client(settings: Settings):
    return OAuth().register(
        "slack",
        client_id=settings.slack_client_id,
        client_secret=settings.slack_client_secret,
        server_metadata_url="https://slack.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid profile email"},
    )


@router.get("/login")
async def login(request: Request):
    request.session.clear()
    redirect_uri = request.app.state.settings.public_url + "/oauth2callback"
    try:
        return await request.app.state.slack.authorize_redirect(request, redirect_uri)
    except LOGIN_ERRORS:
        return RedirectResponse("/?login_error=failed")


@router.get("/oauth2callback")
async def callback(request: Request):
    try:
        token = await request.app.state.slack.authorize_access_token(request)
    except LOGIN_ERRORS:
        return RedirectResponse("/?login_error=failed")
    finally:
        # Authlib의 state 검사가 끝난 뒤 이전 세션과 임시 데이터를 지운다.
        request.session.clear()

    claims = token.get("userinfo") or {}
    if not oidc_identity_ok(claims, request.app.state.settings.slack_team_id):
        return RedirectResponse("/?login_error=workspace")
    email = claims.get("email")
    if not isinstance(email, str) or not email.strip():
        return RedirectResponse("/?login_error=failed")
    request.session.update(email=email, at=int(time.time()))
    return RedirectResponse("/")


@api.get("/me")
def me(request: Request, user: User = Depends(current_user)):
    return {"email": user.email, "role": user.role,
            "can_logout": not login_email(None, request.app.state.settings)}


@api.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}
