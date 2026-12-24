"""로그인 이메일 → 권한 판정, 권한 변경, 조회 기록 (설계 5.5.1)."""
from datetime import UTC, datetime
from enum import StrEnum
from collections.abc import Mapping
from typing import Literal

from sqlalchemy import func, insert, or_, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.orm import Session

from meeting.config import Settings
from meeting.db.tables import access_log, people


class Role(StrEnum):
    NONE = "none"
    VIEWER = "viewer"
    ADMIN = "admin"


Page = Literal["search", "admin"]
_PAGE_ROLES: dict[str, set[Role]] = {
    "search": {Role.VIEWER, Role.ADMIN},
    "admin": {Role.ADMIN},
}


def login_email(oidc_email: str | None, settings: Settings) -> str | None:
    """개발용 우회(dev_login_email)는 env == 'dev'일 때만 쓴다."""
    email = settings.dev_login_email if settings.env == "dev" and settings.dev_login_email else oidc_email
    return email.strip().lower() if email else None


def resolve_role(session: Session, email: str | None,
                 admin_emails: frozenset[str]) -> tuple[int | None, Role]:
    if not email:
        return None, Role.NONE
    email = email.strip().lower()
    query = select(people.c.id, people.c.role, people.c.is_active).where(people.c.email == email)
    row = session.execute(query).first()
    # 화면을 누를 때마다 불리므로, 설정의 관리자가 아직 관리자가 아닐 때만 쓴다.
    if email in {a.strip().lower() for a in admin_emails} and (row is None or row.role != Role.ADMIN):
        stmt = mysql_insert(people).values(email=email, name=email.split("@")[0], role="admin")
        session.execute(stmt.on_duplicate_key_update(role="admin"))
        row = session.execute(query).first()
    if row is None:
        return None, Role.NONE
    if not row.is_active:
        return row.id, Role.NONE
    return row.id, Role(row.role)


def can_view(role: Role, page: Page) -> bool:
    return role in _PAGE_ROLES[page]


def log_access(session: Session, person_id: int, action: str, params: dict) -> None:
    session.execute(insert(access_log).values(
        person_id=person_id, action=action, params=params,
        created_at=datetime.now(UTC).replace(tzinfo=None),
    ))


SLACK_TEAM_CLAIM = "https://slack.com/team_id"


def oidc_identity_ok(claims: Mapping, team_id: str) -> bool:
    """Slack 로그인은 다른 워크스페이스 사용자도 통과하므로, 회사 워크스페이스와 이메일 인증을 확인한다."""
    return bool(team_id) and claims.get(SLACK_TEAM_CLAIM) == team_id and claims.get("email_verified") is True


def require_admin(session: Session, actor: tuple[int | None, Role]) -> int:
    # 콜백은 화면을 열 때의 권한을 갖고 있다. 변경이 끝날 때까지 현재 권한을 잠근다.
    actor_id, role = actor
    if role is not Role.ADMIN or actor_id is None or session.scalar(
        select(people.c.role).where(people.c.id == actor_id, people.c.is_active).with_for_update()
    ) != Role.ADMIN:
        raise PermissionError("활성 관리자만 변경할 수 있습니다")
    return actor_id


def apply_role_change(session: Session, actor: tuple[int | None, Role], target_person_id: int,
                      expected: Role, role: Role) -> bool:
    """화면에서 본 권한(expected)이 DB와 같을 때만 바꾼다. 회수된 권한이 오래된 화면 때문에 되살아나지 않게 한다."""
    actor_id = require_admin(session, actor)
    # 확인과 변경을 UPDATE 한 번으로 처리해, 두 관리자가 동시에 바꿔도 하나만 적용되게 한다.
    result = session.execute(
        update(people).where(people.c.id == target_person_id, people.c.role == expected.value)
        .values(role=role.value))
    if result.rowcount != 1:
        return False
    log_access(session, actor_id, "set_role", {"target_person_id": target_person_id, "role": role.value})
    return True


def role_list(session: Session, query: str, limit: int = 50):
    """관리 화면 권한 목록. 검색어가 없으면 조회자·관리자만, 있으면 이름·이메일 부분 일치(대소문자 무시)."""
    q = query.strip().lower()
    stmt = select(people.c.id, people.c.name, people.c.email, people.c.role)
    if q:
        stmt = stmt.where(or_(func.lower(people.c.name).contains(q, autoescape=True),
                              func.lower(people.c.email).contains(q, autoescape=True)))
    else:
        stmt = stmt.where(people.c.role.in_(("viewer", "admin")))
    return session.execute(stmt.order_by(people.c.name, people.c.id).limit(limit)).all()
