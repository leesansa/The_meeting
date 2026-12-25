"""API 요청마다 로그인과 현재 DB 권한을 확인한다."""
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from meeting.auth import Role, can_view, login_email, resolve_role

SESSION_SECONDS = 12 * 60 * 60


@dataclass(frozen=True)
class User:
    person_id: int | None
    email: str
    role: Role


def db_session(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as session:
        # 채널 동기화는 외부 요청 전에 첫 트랜잭션을 끝내고 같은 세션으로 저장한다.
        yield session
        session.commit()


# 조회 기록 커밋이 끝나야 응답을 보낸다. API에서도 같은 의존성을 써야 트랜잭션을 공유한다.
DbSession = Annotated[Session, Depends(db_session, scope="function")]


def current_user(request: Request, session: DbSession) -> User:
    settings = request.app.state.settings
    # 쿠키가 다시 발급돼도 최초 로그인 시각부터 12시간만 허용한다.
    email = request.session.get("email")
    if email and time.time() >= request.session["at"] + SESSION_SECONDS:
        request.session.clear()
        email = None
    email = login_email(email, settings)
    if not email:
        raise HTTPException(401)
    person_id, role = resolve_role(session, email, settings.admin_emails)
    return User(person_id, email, role)


def require_viewer(user: User = Depends(current_user)) -> User:
    if not can_view(user.role, "search"):
        raise HTTPException(403)
    return user


def require_admin_user(user: User = Depends(current_user)) -> User:
    if not can_view(user.role, "admin"):
        raise HTTPException(403)
    return user


def require_request_header(request: Request) -> None:
    if request.method not in {"GET", "HEAD"} and request.headers.get("X-Meeting-Request") != "1":
        raise HTTPException(403)
