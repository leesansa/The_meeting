from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select

from meeting.auth import Role
from meeting.db.tables import access_log, channels, identities, messages, people
from meeting.identity import apply_identity_link, link_candidates
from meeting.messages import search_messages

AT = datetime(2026, 12, 18, 3, 0)


def person(s, email, name, role="none"):
    s.execute(people.insert().values(email=email, name=name, role=role))
    return s.scalar(select(people.c.id).where(people.c.email == email))


def ident(s, platform, ext, name, person_id=None, n_messages=0):
    s.execute(identities.insert().values(platform=platform, external_id=ext, display_name=name,
                                         person_id=person_id))
    iid = s.scalar(select(identities.c.id).where(identities.c.platform == platform,
                                                 identities.c.external_id == ext))
    if n_messages:
        s.execute(channels.insert().prefix_with("IGNORE").values(
            platform=platform, external_id=f"C-{platform}", name=f"{platform}-ch", enabled=True))
        ch = s.scalar(select(channels.c.id).where(channels.c.external_id == f"C-{platform}"))
        for i in range(n_messages):
            s.execute(messages.insert().values(
                platform=platform, source_id=f"{ext}-{i}", channel_id=ch, identity_id=iid,
                thread_key=f"{ext}-{i}", kind="message", body=f"{name} 발언 {i}",
                permalink="https://x", raw={}, created_at=AT, deleted=False))
    return iid


@pytest.fixture
def world(sessions):
    with sessions.begin() as s:
        admin = person(s, "boss@acme.com", "관리자", "admin")
        viewer = person(s, "view@acme.com", "팀장", "viewer")
        kim = person(s, "kim@acme.com", "김민수")
        d = ident(s, "discord", "7", "민수", n_messages=2)
    return {"admin": admin, "viewer": viewer, "kim": kim, "discord": d}


def logs(sessions):
    with sessions() as s:
        return [r.params for r in s.execute(select(access_log.c.action, access_log.c.params)
                                            .where(access_log.c.action == "link_identity")
                                            .order_by(access_log.c.id))]


def current(sessions, iid):
    with sessions() as s:
        return s.scalar(select(identities.c.person_id).where(identities.c.id == iid))


def test_link_and_unlink_are_logged(sessions, world):
    admin, d, kim = (world["admin"], Role.ADMIN), world["discord"], world["kim"]
    with sessions.begin() as s:
        assert apply_identity_link(s, admin, d, expected_person_id=None, person_id=kim)
    assert current(sessions, d) == kim
    with sessions.begin() as s:
        assert apply_identity_link(s, admin, d, expected_person_id=kim, person_id=None)
    assert current(sessions, d) is None
    assert logs(sessions) == [{"identity_id": d, "from": None, "to": kim},
                              {"identity_id": d, "from": kim, "to": None}]


def test_stale_expected_value_is_not_applied(sessions, world):
    admin, d = (world["admin"], Role.ADMIN), world["discord"]
    with sessions.begin() as s:
        apply_identity_link(s, admin, d, expected_person_id=None, person_id=world["kim"])
    with sessions.begin() as s:
        assert not apply_identity_link(s, admin, d, expected_person_id=None, person_id=world["viewer"])
    assert current(sessions, d) == world["kim"] and len(logs(sessions)) == 1


def test_non_admin_cannot_link(sessions, world):
    with sessions.begin() as s, pytest.raises(PermissionError):
        apply_identity_link(s, (world["viewer"], Role.VIEWER), world["discord"],
                            expected_person_id=None, person_id=world["kim"])
    assert current(sessions, world["discord"]) is None and logs(sessions) == []


def test_candidates_unlinked_first_then_by_message_count(sessions, world):
    with sessions.begin() as s:
        linked_d = ident(s, "discord", "8", "연결됨", person_id=world["kim"])
        busy = ident(s, "discord", "9", "많이 말함", n_messages=5)
        slack_unlinked = ident(s, "slack", "U9", "외부인")
        ident(s, "slack", "U1", "김민수", person_id=world["kim"])
    with sessions() as s:
        order = [c.identity_id for c in link_candidates(s)]
    assert order[:2] == [busy, world["discord"]]
    assert set(order[2:3]) == {slack_unlinked} and order[-1] == linked_d and len(order) == 4


def test_linked_discord_messages_appear_under_person_filter(sessions, world):
    with sessions.begin() as s:
        ident(s, "slack", "U1", "김민수", person_id=world["kim"], n_messages=1)
        apply_identity_link(s, (world["admin"], Role.ADMIN), world["discord"],
                            expected_person_id=None, person_id=world["kim"])
    with sessions() as s:
        rows = search_messages(s, person_id=world["kim"], start=date(2026, 12, 14), end=date(2026, 12, 21))
    assert {r.platform for r in rows} == {"slack", "discord"} and len(rows) == 3
    assert {r.author_name for r in rows} == {"김민수"}


def test_manually_linked_slack_account_stays_listed_for_unlinking(sessions, world):
    admin = (world["admin"], Role.ADMIN)
    with sessions.begin() as s:
        slack = ident(s, "slack", "U7", "이메일 없음")
        apply_identity_link(s, admin, slack, expected_person_id=None, person_id=world["kim"])
    with sessions() as s:
        listed = {c.identity_id: c.person_id for c in link_candidates(s)}
    assert listed.get(slack) == world["kim"]
