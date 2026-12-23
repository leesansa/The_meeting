"""Discord 수집기를 1단계 수집 실행기·저장·조회·주간 자료와 함께 돌린다 (DB 사용)."""
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select, update

from meeting.channels import apply_channel_toggle, sync_channels
from meeting.collectors.discord import DiscordAPI, DiscordCollector, snowflake_from_dt
from meeting.db.tables import channels, collection_state, identities, messages, people
from meeting.digest.threads import load_threads
from meeting.messages import search_messages
from meeting.runner import run_collection
from tests.discord_fake import FakeDiscord, user

NOW = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
AT = NOW - timedelta(hours=3)
KW = dict(rescan_days=7, initial_backfill_days=30, thread_followup_days=30)
KIM = user("7", "김민수")
LEE = user("42", "이지은")


def mid(n: int) -> str:
    return str(snowflake_from_dt(AT) + n)


def run(sessions, fake, now=NOW):
    c = DiscordCollector(DiscordAPI(fake.client(), sleep=lambda s: None), "G1")
    return run_collection(sessions, c, now=now, **KW)


def enable_all(sessions, fake):
    c = DiscordCollector(DiscordAPI(fake.client(), sleep=lambda s: None), "G1")
    with sessions.begin() as s:
        sync_channels(s, "discord", c.list_channels())
        for (cid,) in s.execute(select(channels.c.id)):
            apply_channel_toggle(s, cid, expected=False, enabled=True)


def world():
    """채널 10: 메시지 2건, 그중 하나에서 시작한 스레드에 답글 1건."""
    fake = FakeDiscord()
    fake.add_channel("10", "general")
    t = mid(1)
    fake.add_thread(t, "10")
    fake.add_message("10", t, KIM, "배포 일정 공유", at=AT, thread={"id": t})
    fake.add_message("10", mid(2), LEE, "확인했습니다", at=AT + timedelta(minutes=1))
    fake.add_message(t, mid(3), LEE, "수요일 좋아요", at=AT + timedelta(minutes=2))
    return fake, t


def week(session, **kw):
    return search_messages(session, start=date(2026, 12, 14), end=date(2026, 12, 21), **kw)


def test_collect_saves_messages_and_threads_searchable_by_author(sessions):
    fake, _ = world()
    enable_all(sessions, fake)
    reports = run(sessions, fake)
    assert [r.error for r in reports] == [None]
    with sessions() as s:
        rows = week(s)
    assert sorted((r.author_name, r.body) for r in rows) == [
        ("김민수", "배포 일정 공유"), ("이지은", "수요일 좋아요"), ("이지은", "확인했습니다")]
    assert all(r.platform == "discord" for r in rows)


def test_deleted_message_and_deleted_thread_are_marked(sessions):
    fake, t = world()
    enable_all(sessions, fake)
    run(sessions, fake)
    fake.delete_message("10", mid(2))
    fake.delete_thread(t)
    run(sessions, fake, NOW + timedelta(hours=1))
    with sessions() as s:
        deleted = dict(s.execute(select(messages.c.source_id, messages.c.deleted)).all())
    assert deleted == {t: False, mid(2): True, mid(3): True}


def test_manual_link_survives_recollection(sessions):
    fake, _ = world()
    enable_all(sessions, fake)
    run(sessions, fake)
    with sessions.begin() as s:
        s.execute(people.insert().values(email="kim@acme.com", name="김민수(사내)"))
        pid = s.scalar(select(people.c.id))
        s.execute(update(identities).where(identities.c.external_id == "7").values(person_id=pid))
    KIM["global_name"] = "민수"
    try:
        run(sessions, fake, NOW + timedelta(hours=1))
    finally:
        KIM["global_name"] = "김민수"
    with sessions() as s:
        row = s.execute(select(identities.c.person_id, identities.c.display_name)
                        .where(identities.c.external_id == "7")).one()
        assert row.person_id == pid and row.display_name == "민수"
        assert {r.author_name for r in week(s, person_id=pid)} == {"김민수(사내)"}


def test_intent_off_is_recorded_as_channel_error_and_nothing_saved(sessions):
    fake = FakeDiscord()
    fake.add_channel("10", "a")
    fake.add_channel("11", "b")
    fake.add_message("11", mid(20), LEE, "정상", at=AT)
    enable_all(sessions, fake)
    fake.message_content_intent = False
    run(sessions, fake)
    with sessions() as s:
        errors = dict(s.execute(select(channels.c.name, collection_state.c.last_error)
                                .join(collection_state, collection_state.c.channel_id == channels.c.id)).all())
        assert all("Message Content Intent" in e for e in errors.values()) and len(errors) == 2
        assert week(s) == []


def test_channel_made_private_after_enabling_is_not_collected_and_nothing_deleted(sessions):
    fake, _ = world()
    enable_all(sessions, fake)
    run(sessions, fake)
    fake.make_private("10")
    fake.add_message("10", mid(50), KIM, "비밀 이야기", at=AT + timedelta(minutes=30))
    reports = run(sessions, fake, NOW + timedelta(hours=1))
    assert "공개 채널이 아닙니다" in reports[0].error
    with sessions() as s:
        bodies = {r.body for r in week(s)}
    assert "비밀 이야기" not in bodies and len(bodies) == 3


def test_discord_thread_becomes_one_digest_thread(sessions):
    fake, t = world()
    enable_all(sessions, fake)
    run(sessions, fake)
    with sessions() as s:
        threads = load_threads(s, NOW - timedelta(days=1), NOW)
    by_key = {th.key.split(":")[-1]: th for th in threads}
    assert len(by_key[t].messages) == 2 and by_key[t].platform == "discord"
