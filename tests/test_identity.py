from sqlalchemy import insert, select

from meeting.db.tables import identities, people
from meeting.domain import UserProfile
from meeting.identity import ensure_identity


def test_identity_links_to_person_by_email_case_insensitive(session):
    a = ensure_identity(session, "slack", UserProfile("U1", "민수", "Kim@X.com"))
    session.execute(insert(people).values(email="lee@x.com", name="이지은"))
    b = ensure_identity(session, "slack", UserProfile("U1", "김민수", "kim@x.com"))
    assert a == b
    row = session.execute(select(people.c.email, people.c.role).order_by(people.c.id)).first()
    assert tuple(row) == ("kim@x.com", "none")
    assert session.scalar(select(identities.c.display_name)) == "김민수"


def test_identity_without_email_is_unlinked(session):
    i = ensure_identity(session, "slack", UserProfile("U9", "guest", None))
    assert session.scalar(select(identities.c.person_id).where(identities.c.id == i)) is None
