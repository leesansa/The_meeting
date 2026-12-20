"""플랫폼 계정을 사내 인물(이메일 기준)에 연결한다 (설계 5.2)."""
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from meeting.db.tables import identities, people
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
        values["person_id"] = person_id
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
