import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from meeting.db.tables import digests
from meeting.digest.notion import NotionPublisher
from meeting.digest.runner import run_digest, week_bounds
from meeting.llm import LLMUnavailable
from tests.digest_helpers import NOW, good, kim, msg, seed_week, setup_channel
from tests.fakes import FakeLLM, FakeNotion


TOPICS = json.dumps({"topics": [{"title": "배포", "summary": "배포 일정", "threads": ["T1", "T2"]}]},
                    ensure_ascii=False)


@pytest.fixture
def seeded_week(sessions):
    with sessions() as s:
        seed_week(s)


def refs_of_week(sessions):
    from meeting.db.tables import messages
    with sessions() as s:
        return [f"m{i}" for i in s.scalars(select(messages.c.id).order_by(messages.c.id))]


@pytest.fixture
def scripted_llm_factory(sessions, seeded_week):
    refs = refs_of_week(sessions)   # T1, R1, R2, S1 순서
    return lambda: FakeLLM([good("배포 수요일 확정", refs[2]), good("시안 검토 요청", refs[3]), TOPICS])


def count_digests(sessions):
    with sessions() as s:
        return s.scalar(select(func.count()).select_from(digests))


def content_of(sessions, digest_id):
    with sessions() as s:
        return s.scalar(select(digests.c.content_md).where(digests.c.id == digest_id))


def test_week_bounds_friday_covers_monday_until_now():
    ws, start, end = week_bounds(NOW)
    assert ws == date(2026, 12, 14)
    assert start == datetime(2026, 12, 13, 15, 0, tzinfo=UTC) and end == NOW


def test_week_bounds_explicit_past_week_and_non_monday():
    ws, start, end = week_bounds(datetime(2026, 12, 20, 3, 0, tzinfo=UTC), date(2026, 12, 7))
    assert ws == date(2026, 12, 7) and end == datetime(2026, 12, 13, 15, 0, tzinfo=UTC)
    with pytest.raises(ValueError):
        week_bounds(datetime(2026, 12, 20, tzinfo=UTC), date(2026, 12, 8))


def test_llm_down_writes_nothing_and_never_calls_complete(sessions, seeded_week):
    llm = FakeLLM([], unavailable=True)
    with pytest.raises(LLMUnavailable):
        run_digest(sessions, llm, None, now=NOW, week_start=None, max_chars=6000)
    assert count_digests(sessions) == 0 and llm.calls == []


def test_run_digest_saves_and_rerun_updates_same_row_and_page(sessions, scripted_llm_factory):
    fake = FakeNotion()
    publisher = NotionPublisher(fake, "db1", sleep=lambda s: None)
    r1 = run_digest(sessions, scripted_llm_factory(), publisher, now=NOW, week_start=None, max_chars=6000)
    r2 = run_digest(sessions, scripted_llm_factory(), publisher, now=NOW + timedelta(hours=1),
                    week_start=None, max_chars=6000)
    assert r1.digest_id == r2.digest_id and r1.notion_page_id == r2.notion_page_id
    assert count_digests(sessions) == 1 and len(fake.store) == 1
    skipped = run_digest(sessions, scripted_llm_factory(), None, now=NOW, week_start=None, max_chars=6000)
    assert skipped.notion_page_id is None
    with sessions() as s:
        assert s.scalar(select(digests.c.notion_page_id)) == r1.notion_page_id
    md = content_of(sessions, r1.digest_id)
    assert "배포 수요일 확정" in md and "[원문](https://acme.slack.com/archives/C1/pR2)" in md


def test_failed_thread_is_counted_and_digest_still_created(sessions, seeded_week):
    refs = refs_of_week(sessions)
    llm = FakeLLM(["깨짐", "또 깨짐", good("시안 검토 요청", refs[3])])
    r = run_digest(sessions, llm, None, now=NOW, week_start=None, max_chars=6000)
    assert r.failed_threads == 1
    assert "요약하지 못한 스레드 1건" in content_of(sessions, r.digest_id)


def test_empty_week_creates_no_discussion_digest(sessions):
    r = run_digest(sessions, FakeLLM([]), None, now=NOW, week_start=None, max_chars=6000)
    assert "이번 주에는 수집된 논의가 없습니다." in content_of(sessions, r.digest_id)


def test_notion_failure_keeps_db_digest(sessions, scripted_llm_factory):
    publisher = NotionPublisher(FakeNotion(always_fail="internal_server_error"), "db1", sleep=lambda s: None)
    with pytest.raises(Exception):
        run_digest(sessions, scripted_llm_factory(), publisher, now=NOW, week_start=None, max_chars=6000)
    assert count_digests(sessions) == 1


def test_failed_append_saves_page_id_so_rerun_reuses_page(sessions, seeded_week):
    refs = refs_of_week(sessions)
    many = json.dumps({"summary": {"text": "요약", "refs": [refs[2]]},
                       "decisions": [{"text": f"결정 {i}", "refs": [refs[2]]} for i in range(120)],
                       "open_issues": [], "todos": []}, ensure_ascii=False)
    fake = FakeNotion(fail_next_append_with="validation_error")
    publisher = NotionPublisher(fake, "db1", sleep=lambda s: None)
    with pytest.raises(Exception):
        run_digest(sessions, FakeLLM([many, good("시안", refs[3]), TOPICS]), publisher,
                   now=NOW, week_start=None, max_chars=6000)
    run_digest(sessions, FakeLLM([many, good("시안", refs[3]), TOPICS]), publisher,
               now=NOW, week_start=None, max_chars=6000)
    assert len(fake.store) == 1


def test_db_transaction_is_closed_while_llm_runs(sessions, seeded_week):
    refs = refs_of_week(sessions)
    seen = []

    class Watching(FakeLLM):
        def complete(self, system, user):
            seen.append(sessions.kw["bind"].pool.checkedout())
            return super().complete(system, user)

    run_digest(sessions, Watching([good("a", refs[2]), good("b", refs[3]), TOPICS]), None,
               now=NOW, week_start=None, max_chars=6000)
    assert seen and not any(seen)


def test_future_week_is_rejected():
    with pytest.raises(ValueError):
        week_bounds(NOW, date(2026, 12, 21))


def test_failed_week_keeps_same_named_channels_separate(sessions, seeded_week):
    from meeting.messages import upsert_messages
    with sessions.begin() as s:
        cid = setup_channel(s, "C2")
        upsert_messages(s, cid, [(msg("M", "본문", NOW - timedelta(hours=1), channel="C2"), kim(s))])
    r = run_digest(sessions, FakeLLM(["깨짐"] * 6), None, now=NOW, week_start=None, max_chars=6000)
    md = content_of(sessions, r.digest_id)
    assert "수집된 논의가 없습니다" not in md and "요약하지 못한 스레드 3건" in md
    assert md.count("slack #dev:") == 2
