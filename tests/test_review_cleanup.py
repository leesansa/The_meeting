"""배포 뒤 전체 코드 검토에서 나온 문제."""
import json
from datetime import UTC, datetime, timedelta

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from pydantic import ValidationError
from slack_sdk.errors import SlackApiError
from sqlalchemy import event, insert, select

import meeting.__main__ as cli
from meeting import job_runs as jr
from meeting.auth import Role, resolve_role
from meeting.channels import sync_channels
from meeting.collectors.slack import SlackCollector
from meeting.config import Settings
from meeting.db.tables import channels, messages, people
from meeting.digest.topics import group_topics
from meeting.domain import ChannelInfo, Message, UserProfile
from meeting.identity import ensure_identity
from meeting.jobs import JobOutcome
from meeting.llm import LLMRequestError
from meeting.messages import upsert_messages
from meeting.scheduler import build_scheduler
from tests.fakes import FakeLLM
from tests.test_topics import ts

BASE = dict(database_url="x", _env_file=None)
NOW = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)


@pytest.fixture
def statements(engine):
    seen = []

    def record(conn, cursor, statement, *args):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    yield seen
    event.remove(engine, "before_cursor_execute", record)


def _message(n, body, edited_at=None, raw=None):
    return Message("slack", f"C1:{n}", "C1", "U1", str(n), "message", body, "https://x", raw or {"n": n},
                   NOW + timedelta(seconds=n), edited_at)


# --- 저장: 한 건씩이 아니라 묶어서 ---
def test_messages_are_saved_in_batches(session, statements):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    cid = session.scalar(select(channels.c.id))
    kim = ensure_identity(session, "slack", UserProfile("U1", "김민수", None))
    statements.clear()
    assert upsert_messages(session, cid, [(_message(n, f"글 {n}"), kim) for n in range(250)]) == 250
    assert len(statements) <= 3
    # 다시 저장하면 행마다 자기 값으로 고쳐진다
    upsert_messages(session, cid, [(_message(n, f"고침 {n}", edited_at=NOW if n % 2 else None), kim)
                                   for n in range(250)])
    rows = session.execute(select(messages.c.source_id, messages.c.body, messages.c.edited_at,
                                  messages.c.raw)).all()
    assert len(rows) == 250
    for r in rows:
        n = int(r.source_id.split(":")[1])
        assert r.body == f"고침 {n}" and (r.edited_at is not None) == bool(n % 2) and r.raw == {"n": n}


def test_same_message_twice_in_one_batch_keeps_the_last(session):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    cid = session.scalar(select(channels.c.id))
    kim = ensure_identity(session, "slack", UserProfile("U1", "김민수", None))
    upsert_messages(session, cid, [(_message(1, "처음"), kim), (_message(1, "나중"), kim)])
    assert session.scalars(select(messages.c.body)).all() == ["나중"]


def test_saving_nothing_is_fine(session):
    assert upsert_messages(session, 1, []) == 0
    sync_channels(session, "slack", [])


def test_channels_are_synced_in_one_statement(session, statements):
    statements.clear()
    sync_channels(session, "slack", [ChannelInfo(f"C{n}", f"ch{n}") for n in range(50)])
    assert len(statements) == 1
    assert len(session.scalars(select(channels.c.id)).all()) == 50


# --- 관리자가 화면을 누를 때마다 DB에 쓰지 않는다 ---
def test_existing_admin_is_only_read(session, statements):
    admins = frozenset({"boss@x.com"})
    first = resolve_role(session, "boss@x.com", admins)
    statements.clear()
    assert resolve_role(session, "boss@x.com", admins) == first
    assert not any(s.startswith(("INSERT", "UPDATE")) for s in statements)


def test_configured_admin_is_restored_after_demotion(session):
    session.execute(insert(people).values(email="boss@x.com", name="대표", role="none"))
    assert resolve_role(session, "boss@x.com", frozenset({"boss@x.com"}))[1] is Role.ADMIN


def test_inactive_configured_admin_stays_blocked(session):
    session.execute(insert(people).values(email="boss@x.com", name="대표", role="none", is_active=False))
    assert resolve_role(session, "boss@x.com", frozenset({"boss@x.com"}))[1] is Role.NONE


# --- 주제 묶기 요청이 거절돼도 자료는 만들어진다 ---
def test_rejected_topic_request_falls_back_to_own_topics():
    llm = FakeLLM([LLMRequestError("context too long")])
    topics = group_topics(llm, [ts("1:A", "배포"), ts("1:B", "디자인")])
    assert [t.thread_keys for t in topics] == [("1:A",), ("1:B",)]
    assert len(llm.calls) == 1


def test_topic_with_malformed_threads_is_ignored():
    llm = FakeLLM([json.dumps({"topics": [{"title": "배포", "threads": 1}]})])
    assert len(group_topics(llm, [ts("1:A", "배포"), ts("1:B", "디자인")])) == 2


# --- 설정 ---
def test_team_id_with_channel_id_is_rejected():
    with pytest.raises(ValidationError, match="T로 시작"):
        Settings(**BASE, slack_team_id="T0123/C0456")
    assert Settings(**BASE, slack_team_id=" T0123 ").slack_team_id == "T0123"
    assert Settings(**BASE).slack_team_id == ""


def test_blank_digest_schedule_turns_weekly_job_off():
    settings = Settings(**BASE, schedule_digest_cron="")
    sched = BackgroundScheduler(timezone="UTC")
    build_scheduler(settings, run_daily=lambda: None, run_digest=lambda *a: JobOutcome("ok", ""),
                    scheduler=sched)
    assert [j.id for j in sched.get_jobs()] == ["daily"]
    with pytest.raises(ValidationError):  # 매일 수집은 끌 수 없다
        Settings(**BASE, schedule_collect_cron="")


def test_health_skips_digest_warning_when_weekly_job_is_off(session):
    warnings = jr.job_health_warnings(session, NOW, digest_enabled=False)
    assert len(warnings) == 1 and "매일 수집" in warnings[0]


# --- 명령어 오류는 할 일을 알려준다 ---
def _failing_slack(code):
    class Client:
        def conversations_list(self, **kw):
            raise SlackApiError("failed", {"ok": False, "error": code})
    return SlackCollector(Client(), "acme")


@pytest.mark.parametrize(("code", "hint"), [
    ("missing_scope", "channels:read"), ("invalid_auth", "MEETING_SLACK_BOT_TOKEN"), ("ratelimited", "ratelimited")])
def test_sync_channels_explains_slack_errors(monkeypatch, capsys, code, hint):
    monkeypatch.setattr(cli, "get_settings", lambda: None)
    monkeypatch.setattr(cli, "_sessions", lambda settings: None)
    monkeypatch.setattr(cli, "make_collector", lambda platform, settings: _failing_slack(code))
    assert cli.main(["sync-channels", "slack"]) == 1
    assert hint in capsys.readouterr().out


# --- 여러 채널의 스레드 부모를 섞지 않는다 ---
def test_parent_lookup_matches_channel_and_thread_together(session):
    from meeting.digest.threads import load_threads
    sync_channels(session, "slack", [ChannelInfo("C1", "dev"), ChannelInfo("C2", "ops")])
    c1, c2 = session.scalars(select(channels.c.id).order_by(channels.c.id)).all()
    kim = ensure_identity(session, "slack", UserProfile("U1", "김민수", None))
    old, start = NOW - timedelta(days=10), NOW - timedelta(days=1)

    def msg(sid, key, kind, at):
        return Message("slack", sid, "C", "U1", key, kind, sid, "https://x", {}, at, None)

    upsert_messages(session, c1, [(msg("c1-old", "k", "message", old), kim), (msg("c1-new", "k", "reply", NOW), kim)])
    upsert_messages(session, c2, [(msg("c2-old", "k", "message", old), kim)])
    threads = load_threads(session, start, NOW + timedelta(hours=1))
    assert [[m.body for m in t.messages] for t in threads] == [["c1-old", "c1-new"]]
