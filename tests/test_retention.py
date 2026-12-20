from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, insert, select

from meeting.db.tables import access_log, digests, messages, people
from meeting.messages import upsert_messages
from meeting.retention import purge_expired_messages
from tests.digest_helpers import kim, msg, setup_channel

NOW = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)


def _seed(session, ages_days):
    cid, k = setup_channel(session), kim(session)
    upsert_messages(session, cid, [(msg(f"M{i}", f"본문{i}", NOW - timedelta(days=d)), k)
                                   for i, d in enumerate(ages_days)])
    session.commit()


def _bodies(session):
    return sorted(session.scalars(select(messages.c.body)))


def test_purge_deletes_only_expired_messages(sessions, session):
    _seed(session, [400, 366, 364, 1])
    assert purge_expired_messages(sessions, now=NOW, days=365) == 2
    session.expire_all()
    assert _bodies(session) == ["본문2", "본문3"]


def test_purge_keeps_digests_and_access_log(sessions, session):
    _seed(session, [400])
    old = (NOW - timedelta(days=800)).replace(tzinfo=None)
    session.execute(insert(digests).values(week_start=date(2024, 1, 1), period_end=old, content_md="x",
                                           model="m", created_at=old, updated_at=old))
    pid = session.scalar(select(people.c.id))
    session.execute(insert(access_log).values(person_id=pid, action="search", params={}, created_at=old))
    session.commit()
    purge_expired_messages(sessions, now=NOW, days=365)
    assert session.scalar(select(func.count()).select_from(digests)) == 1
    assert session.scalar(select(func.count()).select_from(access_log)) == 1


def test_purge_loops_over_batches(sessions, session):
    _seed(session, [400, 401, 402, 403, 404, 10])
    assert purge_expired_messages(sessions, now=NOW, days=365, batch=2) == 5
    session.expire_all()
    assert _bodies(session) == ["본문5"]


def test_purge_nothing_returns_zero(sessions, session):
    _seed(session, [1])
    assert purge_expired_messages(sessions, now=NOW, days=365) == 0


def test_messages_created_at_index_exists(session):
    from sqlalchemy import text
    rows = session.execute(text("SHOW INDEX FROM messages WHERE Key_name = 'ix_messages_created_at'")).all()
    assert [r.Column_name for r in rows] == ["created_at"]
