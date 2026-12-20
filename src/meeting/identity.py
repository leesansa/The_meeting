"""플랫폼 계정을 사내 인물(이메일 기준)에 연결한다 (설계 5.2)."""
from dataclasses import dataclass

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from meeting.auth import Role, log_access
from meeting.db.tables import identities, messages, people
from meeting.domain import Platform, UserProfile


def _person_id_for_email(session: Session, email: str, name: str) -> int:
    email = email.strip().lower()
    stmt = insert(people).values(email=email, name=name[:100] or email)
    stmt = stmt.on_duplicate_key_update(id=people.c.id)  # 이미 있으면 그대로
    session.execute(stmt)
    return session.scalar(select(people.c.id).where(people.c.email == email))


def ensure_identity(session: Session, platform: Platform, profile: UserProfile) -> int:
    person_id = (
        _person_id_for_email(session, profile.email, profile.display_name)
        if profile.email else None
    )
    values = {"display_name": profile.display_name[:100]}
    if person_id is not None:
        # 관리자가 직접 연결하거나 푼 계정은 나중에 이메일이 생겨도 그대로 둔다.
        values["person_id"] = case(
            (identities.c.linked_manually, identities.c.person_id), else_=person_id)
    stmt = insert(identities).values(
        platform=platform, external_id=profile.external_id, person_id=person_id,
        display_name=values["display_name"],
    ).on_duplicate_key_update(**values)
    session.execute(stmt)
    return session.scalar(
        select(identities.c.id).where(
            identities.c.platform == platform,
            identities.c.external_id == profile.external_id,
        )
    )


@dataclass(frozen=True)
class LinkCandidate:
    identity_id: int
    platform: str
    external_id: str
    display_name: str | None
    person_id: int | None
    message_count: int


def link_candidates(session: Session) -> list[LinkCandidate]:
    """Discord 계정 전부, 사람과 연결되지 않은 계정, 관리자가 직접 연결한 계정(되돌릴 수 있게).
    미연결 먼저, 그다음 발언 수 많은 순."""
    count = (select(func.count()).select_from(messages)
             .where(messages.c.identity_id == identities.c.id, messages.c.deleted.is_(False))
             .correlate(identities).scalar_subquery())
    rows = session.execute(
        select(identities.c.id, identities.c.platform, identities.c.external_id,
               identities.c.display_name, identities.c.person_id, count.label("n"))
        .where(or_(identities.c.platform == "discord", identities.c.person_id.is_(None),
                      identities.c.linked_manually))
        .order_by(identities.c.person_id.is_not(None), count.desc(), identities.c.id)
    ).all()
    return [LinkCandidate(*r) for r in rows]


def apply_identity_link(session: Session, actor: tuple[int, Role], identity_id: int, *,
                        expected_person_id: int | None, person_id: int | None) -> bool:
    """관리자가 계정을 사람과 연결(person_id) 또는 해제(None)한다.
    화면에서 본 값(expected_person_id)이 DB와 다르면 다른 관리자가 먼저 바꾼 것이므로 적용하지 않는다."""
    if actor[1] != Role.ADMIN:
        raise PermissionError("계정 연결은 관리자만 할 수 있습니다")
    # 읽고 비교한 뒤 쓰면 두 관리자가 동시에 바꿀 때 둘 다 적용되므로, 조건부 UPDATE 한 번으로 처리한다.
    result = session.execute(
        update(identities)
        .where(identities.c.id == identity_id,
               identities.c.person_id.is_not_distinct_from(expected_person_id))
        .values(person_id=person_id, linked_manually=True)
    )
    if result.rowcount != 1:
        return False
    log_access(session, actor[0], "link_identity",
               {"identity_id": identity_id, "from": expected_person_id, "to": person_id})
    return True
