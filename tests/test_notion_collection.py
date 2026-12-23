"""Notion 수집기를 수집 실행기·저장·조회·계정 연결·주간 자료와 함께 돌린다 (DB 사용)."""
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from meeting.channels import apply_channel_toggle, sync_channels
from meeting.collectors.notion import NotionCollector
from meeting.db.tables import channels, messages, people
from meeting.digest.threads import load_threads
from meeting.domain import UserProfile
from meeting.identity import ensure_identity, link_candidates
from meeting.messages import search_messages
from meeting.notion_api import NotionCaller
from meeting.runner import run_collection
from tests.notion_fake_workspace import FakeWorkspace

NOW = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
AT = NOW - timedelta(hours=5)
OLD = NOW - timedelta(days=90)
KW = dict(rescan_days=7, initial_backfill_days=30, thread_followup_days=30)


def collector(ws):
    return NotionCollector(ws.client, NotionCaller(sleep=lambda s: None))


def world():
    ws = FakeWorkspace()
    ws.add_user("u-kim", "김민수(노션)", email="Kim@Acme.com")
    ws.add_user("u-park", "박서준")
    ws.add_page("p-a", "회의록", parent=("workspace", ""), created_by="u-kim", created_at=OLD)
    ws.add_page("p-1", "배포 계획", parent=("page_id", "p-a"), created_by="u-kim", last_edited_by="u-park",
                created_at=OLD, edited_at=AT)
    ws.add_comment("p-1", "c-1", "u-kim", "수요일 배포 찬성", at=AT + timedelta(minutes=5), discussion_id="d-1")
    return ws


def enable_all(sessions, ws):
    with sessions.begin() as s:
        sync_channels(s, "notion", collector(ws).list_channels())
        for (cid,) in s.execute(select(channels.c.id)):
            apply_channel_toggle(s, cid, expected=False, enabled=True)


def run(sessions, ws, now=NOW):
    return run_collection(sessions, collector(ws), now=now, **KW)


def week(s, **kw):
    return search_messages(s, start=date(2026, 12, 14), end=date(2026, 12, 21), **kw)


def test_notion_author_with_slack_email_is_the_same_person(sessions):
    with sessions.begin() as s:
        ensure_identity(s, "slack", UserProfile("U1", "김민수", "kim@acme.com"))
    ws = world()
    enable_all(sessions, ws)
    assert [r.error for r in run(sessions, ws)] == [None]
    with sessions() as s:
        pid = s.scalar(select(people.c.id).where(people.c.email == "kim@acme.com"))
        rows = week(s, person_id=pid)
    assert [(r.platform, r.body) for r in rows] == [("notion", "수요일 배포 찬성")]
    assert rows[0].author_name == "김민수"


def test_resolved_comment_is_not_marked_deleted(sessions):
    ws = world()
    enable_all(sessions, ws)
    run(sessions, ws)
    ws.resolve_comment("c-1")
    run(sessions, ws, NOW + timedelta(hours=1))
    with sessions() as s:
        assert s.scalar(select(messages.c.deleted).where(messages.c.source_id == "c-1")) is False


def test_user_without_email_shows_in_link_candidates(sessions):
    ws = world()
    enable_all(sessions, ws)
    run(sessions, ws)
    with sessions() as s:
        unlinked = {(c.platform, c.display_name) for c in link_candidates(s) if c.person_id is None}
    assert ("notion", "박서준") in unlinked


def test_page_edits_and_comments_become_one_digest_thread(sessions):
    ws = world()
    enable_all(sessions, ws)
    run(sessions, ws)
    with sessions() as s:
        threads = load_threads(s, NOW - timedelta(days=1), NOW)
    assert len(threads) == 1 and threads[0].platform == "notion"
    assert sorted(m.body for m in threads[0].messages) == ["[수정] 배포 계획", "수요일 배포 찬성"]


def test_rerun_does_not_duplicate_records(sessions):
    ws = world()
    enable_all(sessions, ws)
    run(sessions, ws)
    run(sessions, ws, NOW + timedelta(hours=1))
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(messages)) == 2


def test_comment_on_old_page_found_through_follow_threads(sessions):
    ws = world()
    enable_all(sessions, ws)
    run(sessions, ws)
    ws.add_page("p-old", "오래된 문서", parent=("page_id", "p-a"), created_by="u-kim", created_at=OLD)
    ws.add_comment("p-1", "c-2", "u-park", "추가 의견", at=NOW + timedelta(minutes=30), discussion_id="d-2")
    ws.pages["p-1"]["last_edited_time"] = (AT).isoformat().replace("+00:00", "Z")
    run(sessions, ws, NOW + timedelta(days=10))
    with sessions() as s:
        assert s.scalar(select(func.count()).where(messages.c.source_id == "c-2")) == 1
