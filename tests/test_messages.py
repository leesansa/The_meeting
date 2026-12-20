from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from meeting.channels import sync_channels
from meeting.db.tables import channels, identities
from meeting.domain import ChannelInfo, Message, UserProfile
from meeting.identity import ensure_identity
from meeting.messages import mark_missing_deleted, search_messages, upsert_messages

T0 = datetime(2026, 12, 18, 3, 0, tzinfo=UTC)


def make_msg(source_id, body, created_at=T0, kind="message", thread_key=None):
    return Message(
        platform="slack", source_id=source_id, channel_external_id="C1",
        author_external_id="U?", thread_key=thread_key, kind=kind, body=body,
        permalink=f"https://acme.slack.com/archives/C1/p{source_id}", raw={},
        created_at=created_at, edited_at=None,
    )


@pytest.fixture
def slack_channel(session):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    return session.scalar(select(channels.c.id))


@pytest.fixture
def kim(session):
    return ensure_identity(session, "slack", UserProfile("U1", "김민수", "kim@x.com"))


@pytest.fixture
def lee(session):
    return ensure_identity(session, "slack", UserProfile("U2", "이지은", "lee@x.com"))


@pytest.fixture
def seeded(session, slack_channel, kim):
    upsert_messages(session, slack_channel, [
        (make_msg("C1:1", "결제 모듈 배포"), kim),
        (make_msg("C1:2", "디자인 시안 검토"), kim),
        (make_msg("C1:3", "결제는 대기 중"), kim),
    ])
    session.commit()  # InnoDB 전문 검색 색인은 커밋된 행만 본다


def person_of(session, identity_id):
    return session.scalar(select(identities.c.person_id).where(identities.c.id == identity_id))


def test_upsert_updates_edited_body_without_duplicate(session, slack_channel, kim):
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "배포는 화요일"), kim)])
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "배포는 수요일"), kim)])
    assert [r.body for r in search_messages(session)] == ["배포는 수요일"]


def test_korean_keyword_search(session, seeded):
    assert {r.body for r in search_messages(session, keyword="결제")} == {"결제 모듈 배포", "결제는 대기 중"}
    assert [r.body for r in search_messages(session, keyword="결제 배포")] == ["결제 모듈 배포"]


def test_single_character_keyword_falls_back_to_like(session, slack_channel, kim):
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "돈 문제 정리"), kim)])
    assert len(search_messages(session, keyword="돈")) == 1


def test_operator_only_keyword_means_no_filter(session, seeded):
    assert len(search_messages(session, keyword='+-"*')) == 3


def test_date_range_uses_kst_boundaries(session, slack_channel, kim):
    kst = ZoneInfo("Asia/Seoul")
    upsert_messages(session, slack_channel, [
        (make_msg("C1:a", "포함", datetime(2026, 12, 20, 23, 59, tzinfo=kst)), kim),
        (make_msg("C1:b", "제외", datetime(2026, 12, 21, 0, 0, tzinfo=kst)), kim),
    ])
    rows = search_messages(session, start=date(2026, 12, 20), end=date(2026, 12, 20))
    assert [r.body for r in rows] == ["포함"]
    assert rows[0].created_at_kst.hour == 23


def test_filter_by_person_and_deleted_excluded(session, slack_channel, kim, lee):
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "a"), kim), (make_msg("C1:2", "b"), lee)])
    mark_missing_deleted(session, slack_channel, T0, {"C1:2"}, set())
    assert search_messages(session, person_id=person_of(session, kim)) == []
    assert [r.body for r in search_messages(session)] == ["b"]
    assert [r.author_name for r in search_messages(session)] == ["이지은"]


def test_reply_only_deleted_when_its_thread_was_scanned(session, slack_channel, kim):
    upsert_messages(session, slack_channel, [
        (make_msg("C1:r1", "답1", kind="reply", thread_key="T1"), kim),
        (make_msg("C1:r2", "답2", kind="reply", thread_key="T2"), kim),
    ])
    assert mark_missing_deleted(session, slack_channel, T0, set(), {"T1"}) == 1
    assert [r.body for r in search_messages(session)] == ["답2"]


def test_english_stopword_terms_are_found(session, slack_channel, kim):
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "API 응답이 main 브랜치에서 느림"), kim)])
    session.commit()
    assert len(search_messages(session, keyword="api")) == 1
    assert len(search_messages(session, keyword="main")) == 1


def test_hyphenated_term_is_found(session, slack_channel, kim):
    upsert_messages(session, slack_channel, [(make_msg("C1:1", "다음주 on-call 일정"), kim)])
    session.commit()
    assert len(search_messages(session, keyword="on-call")) == 1


def test_recent_thread_keys_include_comment_threads(session, slack_channel, kim):
    from meeting.messages import recent_thread_keys
    upsert_messages(session, slack_channel, [
        (make_msg("c1", "댓글", kind="comment", thread_key="PAGE1"), kim),
        (make_msg("r1", "답글", kind="reply", thread_key="T1"), kim),
        (make_msg("m1", "메시지", kind="message", thread_key="M1"), kim),
    ])
    keys = set(recent_thread_keys(session, slack_channel, datetime(2026, 12, 1, tzinfo=UTC)))
    assert keys == {"PAGE1", "T1"}
