"""로그인 이메일 → 권한 판정, 권한 변경, 조회 기록 (설계 5.5.1)."""
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from sqlalchemy import insert, select, update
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
    if email in {a.strip().lower() for a in admin_emails}:
        stmt = mysql_insert(people).values(email=email, name=email.split("@")[0], role="admin")
        session.execute(stmt.on_duplicate_key_update(role="admin"))
    row = session.execute(
        select(people.c.id, people.c.role, people.c.is_active).where(people.c.email == email)
    ).first()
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


def set_role(session: Session, actor: tuple[int | None, Role], target_person_id: int,
             role: Role) -> None:
    actor_id, actor_role = actor
    if actor_role is not Role.ADMIN or actor_id is None:
        raise PermissionError("권한 변경은 관리자만 할 수 있습니다")
    session.execute(update(people).where(people.c.id == target_person_id).values(role=role.value))
    log_access(session, actor_id, "set_role", {"target_person_id": target_person_id, "role": role.value})
