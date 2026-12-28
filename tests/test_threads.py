from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from sqlalchemy import select

from meeting.channels import sync_channels
from meeting.db.tables import channels
from meeting.digest.threads import Thread, ThreadMessage, chunk_thread, load_threads, thread_text
from meeting.domain import ChannelInfo, UserProfile
from meeting.identity import ensure_identity
from meeting.messages import KST, upsert_messages
from tests.digest_helpers import (WEEK_END_UTC, WEEK_START_UTC, kim, mark_deleted, msg, seed_week,
                                  setup_channel)

NOW_KST = datetime(2026, 12, 18, 14, 2, tzinfo=KST)


def test_groups_by_thread_and_orders_by_time(session):
    seed_week(session)
    threads = load_threads(session, WEEK_START_UTC, WEEK_END_UTC)
    assert [len(t.messages) for t in threads] == [3, 1]
    assert threads[0].messages[0].ref.startswith("m")
    assert threads[0].messages[0].author == "김민수"
    assert threads[0].channel_name == "dev"


@pytest.mark.parametrize("platform", ["slack", "notion"])
def test_no_parent_query_for_complete_threads_or_notion(session, platform):
    if platform == "slack":
        seed_week(session)
    else:
        sync_channels(session, "notion", [ChannelInfo("C1", "wiki")])
        cid = session.scalar(select(channels.c.id))
        uid = ensure_identity(session, "notion", UserProfile("U", "김", None))
        upsert_messages(session, cid, [
            (replace(msg(kind, kind, NOW_KST, kind, "P1"), platform="notion"), uid)
            for kind in ("page_edit", "comment")
        ])
    with patch.object(session, "execute", wraps=session.execute) as execute:
        threads = load_threads(session, WEEK_START_UTC, WEEK_END_UTC)
    assert sum(len(t.messages) for t in threads) == (4 if platform == "slack" else 2)
    assert execute.call_count == 1


def test_parent_outside_week_is_included_for_context(session):
    cid = setup_channel(session)
    k = kim(session)
    upsert_messages(session, cid, [
        (msg("P0", "지난주에 올린 부모 글", datetime(2026, 12, 10, tzinfo=UTC)), k),
        (msg("P1", "이번 주 답글", datetime(2026, 12, 15, tzinfo=UTC), "reply", "P0"), k),
    ])
    session.commit()
    t = load_threads(session, WEEK_START_UTC, WEEK_END_UTC)[0]
    assert [m.body for m in t.messages] == ["지난주에 올린 부모 글", "이번 주 답글"]


def test_deleted_messages_are_excluded(session):
    seed_week(session)
    mark_deleted(session, "C1:S1")
    bodies = [m.body for t in load_threads(session, WEEK_START_UTC, WEEK_END_UTC) for m in t.messages]
    assert "디자인 시안 검토 부탁드려요" not in bodies


def test_thread_text_format():
    t = Thread("1:T", "slack", "dev", [ThreadMessage("m12", "김민수", NOW_KST, "배포\n일정", "u")])
    assert thread_text(t) == "[m12] 김민수 (12-18 14:02): 배포 일정"


def test_long_thread_is_chunked_within_limit():
    t = Thread("1:T", "slack", "dev",
               [ThreadMessage(f"m{i}", "김", NOW_KST, "가" * 100, "u") for i in range(50)])
    chunks = chunk_thread(t, 1000)
    assert len(chunks) > 1
    assert all(len(thread_text(c)) <= 1000 for c in chunks)
    assert [m.ref for c in chunks for m in c.messages] == [f"m{i}" for i in range(50)]


def test_single_huge_message_is_truncated():
    t = Thread("1:T", "slack", "dev", [ThreadMessage("m1", "김", NOW_KST, "가" * 5000, "u")])
    [c] = chunk_thread(t, 1000)
    assert len(thread_text(c)) <= 1000 and c.messages[0].body.endswith("…(생략)")


def test_long_author_name_is_shortened_and_lines_fit():
    t = Thread("1:T", "slack", "dev",
               [ThreadMessage(f"m{i}", "이" * 300, NOW_KST, "가" * 150, "u") for i in range(3)])
    chunks = chunk_thread(t, 200)
    lines = [line for c in chunks for line in thread_text(c).split("\n")]
    assert lines and all(len(line) <= 200 for line in lines)
    assert "이" * 40 + "…" in lines[0]
