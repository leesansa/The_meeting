from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from meeting import jobs
from meeting.channels import apply_channel_toggle, sync_channels
from meeting.config import Settings
from meeting.db.tables import channels, messages
from meeting.digest.runner import DigestResult
from meeting.domain import ChannelInfo, CollectResult, Message, UserProfile
from meeting.job_runs import recent_runs
from meeting.messages import upsert_messages
from tests.digest_helpers import kim, msg, setup_channel
from tests.fakes import FakeLLM

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)  # 21일(월) 03:00 KST
BASE = dict(database_url="x", _env_file=None)
ALL = dict(slack_bot_token="xoxb-t", discord_bot_token="d", discord_guild_id="g", notion_reader_token="n")


class Recorder:
    def __init__(self, ok=True):
        self.texts, self.ok = [], ok

    def send(self, text):
        self.texts.append(text)
        return self.ok


class FakeCollector:
    def __init__(self, platform, plan):
        self.platform, self.plan = platform, plan

    def collect(self, channel_external_id, oldest, follow_threads):
        r = self.plan[channel_external_id]
        if isinstance(r, Exception):
            raise r
        return CollectResult([Message(self.platform, f"{channel_external_id}:{i}", channel_external_id, "U1", None,
                                      "message", "비밀 본문", "https://x", {}, NOW - timedelta(hours=1), None)
                              for i in range(r)], set())

    def user_profile(self, external_id):
        return UserProfile(external_id, "김민수", "kim@x.com")


def _channel(sessions, platform, ext, name):
    with sessions.begin() as s:
        sync_channels(s, platform, [ChannelInfo(ext, name)])
        cid = s.scalar(select(channels.c.id).where(channels.c.external_id == ext))
        apply_channel_toggle(s, cid, expected=False, enabled=True)


def _old_message(sessions):
    with sessions.begin() as s:
        cid = setup_channel(s, ext="OLD", name="old")
        upsert_messages(s, cid, [(msg("X", "오래된 글", NOW - timedelta(days=400), channel="OLD"), kim(s))])


def _count(sessions):
    with sessions() as s:
        return s.scalar(select(func.count()).select_from(messages))


def test_configured_platforms():
    assert jobs.configured_platforms(Settings(**BASE)) == []
    assert jobs.configured_platforms(Settings(**BASE, **ALL)) == ["slack", "discord", "notion"]
    assert jobs.configured_platforms(Settings(**BASE, discord_bot_token="d")) == []
    assert jobs.configured_platforms(Settings(**BASE, notion_reader_token="n")) == ["notion"]


def test_daily_job_collects_each_platform_then_purges(sessions):
    _channel(sessions, "slack", "C1", "dev")
    _channel(sessions, "discord", "D1", "general")
    _old_message(sessions)
    fakes = {"slack": FakeCollector("slack", {"C1": 2}), "discord": FakeCollector("discord", {"D1": 1})}
    note = Recorder()
    out = jobs.daily_job(sessions, Settings(**BASE, slack_bot_token="x", discord_bot_token="d",
                                            discord_guild_id="g"),
                         now=NOW, collector_for=fakes.__getitem__, notifier=note)
    assert out.status == "ok" and note.texts == []
    assert "slack 저장 2건" in out.summary and "discord 저장 1건" in out.summary
    assert "보관 기간 정리 1건" in out.summary
    assert _count(sessions) == 3
    with sessions() as s:
        runs = recent_runs(s)
    assert [(r.job, r.status) for r in runs] == [("daily", "ok")]


def test_daily_job_channel_error_warns_with_channel_name(sessions):
    _channel(sessions, "slack", "C1", "dev")
    _channel(sessions, "slack", "C2", "design")
    fakes = {"slack": FakeCollector("slack", {"C1": 1, "C2": RuntimeError("not_in_channel")})}
    note = Recorder()
    out = jobs.daily_job(sessions, Settings(**BASE, slack_bot_token="x"), now=NOW,
                         collector_for=fakes.__getitem__, notifier=note)
    assert out.status == "warning"
    text = "\n".join(note.texts)
    assert "'design'" in text and "not_in_channel" in text and "비밀 본문" not in text


def test_daily_job_platform_crash_does_not_stop_others(sessions):
    _channel(sessions, "discord", "D1", "general")
    _old_message(sessions)

    def factory(platform):
        if platform == "slack":
            raise ValueError("MEETING_SLACK_BOT_TOKEN 오류")
        return FakeCollector("discord", {"D1": 1})

    note = Recorder()
    out = jobs.daily_job(sessions, Settings(**BASE, slack_bot_token="x", discord_bot_token="d",
                                            discord_guild_id="g"),
                         now=NOW, collector_for=factory, notifier=note)
    assert out.status == "warning" and "slack" in "\n".join(note.texts)
    assert "discord 저장 1건" in out.summary and "보관 기간 정리 1건" in out.summary


def test_daily_job_all_platforms_failing_is_failed(sessions):
    def factory(platform):
        raise ValueError("토큰 오류")

    out = jobs.daily_job(sessions, Settings(**BASE, slack_bot_token="x"), now=NOW,
                         collector_for=factory, notifier=Recorder())
    assert out.status == "failed"


def test_daily_job_survives_notifier_failure(sessions):
    _channel(sessions, "slack", "C1", "dev")
    _channel(sessions, "slack", "C2", "design")
    fakes = {"slack": FakeCollector("slack", {"C1": RuntimeError("boom"), "C2": 1})}
    out = jobs.daily_job(sessions, Settings(**BASE, slack_bot_token="x"), now=NOW,
                         collector_for=fakes.__getitem__, notifier=Recorder(ok=False))
    assert out.status == "warning"
    with sessions() as s:
        assert recent_runs(s)[0].status == "warning"


def test_digest_job_llm_down_defers_then_fails(sessions):
    settings = Settings(**BASE, digest_max_retries=3)
    note = Recorder()
    first = jobs.digest_job(sessions, settings, now=NOW, week_start=date(2026, 12, 14),
                            llm=FakeLLM([], unavailable=True), publisher=None, notifier=note)
    assert first.status == "deferred" and "미룹니다" in note.texts[-1] and "1/3" in note.texts[-1]
    last = jobs.digest_job(sessions, settings, now=NOW, week_start=date(2026, 12, 14),
                           llm=FakeLLM([], unavailable=True), publisher=None, notifier=note, attempt=4)
    assert last.status == "failed" and "모두 실패" in note.texts[-1]
    with sessions() as s:
        assert [r.status for r in recent_runs(s)] == ["failed", "deferred"]


def test_digest_job_success_and_warning(sessions, monkeypatch):
    results = iter([DigestResult(date(2026, 12, 14), 1, "page-1", 0),
                    DigestResult(date(2026, 12, 14), 1, None, 2)])
    monkeypatch.setattr(jobs, "run_digest", lambda *a, **k: next(results))
    note = Recorder()
    ok = jobs.digest_job(sessions, Settings(**BASE), now=NOW, week_start=None,
                         llm=FakeLLM([]), publisher=object(), notifier=note)
    assert ok.status == "ok" and "게시했습니다" in note.texts[-1] and "2026-12-14" in note.texts[-1]
    warn = jobs.digest_job(sessions, Settings(**BASE), now=NOW, week_start=None,
                           llm=FakeLLM([]), publisher=None, notifier=note)
    assert warn.status == "warning" and "2" in warn.summary


def test_digest_job_unexpected_error_is_failed(sessions, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("notion down")

    monkeypatch.setattr(jobs, "run_digest", boom)
    note = Recorder()
    out = jobs.digest_job(sessions, Settings(**BASE), now=NOW, week_start=None,
                          llm=FakeLLM([]), publisher=None, notifier=note)
    assert out.status == "failed" and "notion down" in note.texts[-1]


def test_week_of_uses_korea_time():
    from meeting.digest.runner import week_of
    assert week_of(datetime(2026, 12, 20, 16, 0, tzinfo=UTC)) == date(2026, 12, 21)
    assert week_of(datetime(2026, 12, 19, 3, 0, tzinfo=UTC)) == date(2026, 12, 14)


def test_daily_job_platform_with_all_channels_failing_is_failed(sessions):
    _channel(sessions, "slack", "C1", "dev")
    _channel(sessions, "slack", "C2", "design")
    fakes = {"slack": FakeCollector("slack", {"C1": RuntimeError("invalid_auth"), "C2": RuntimeError("invalid_auth")})}
    out = jobs.daily_job(sessions, Settings(**BASE, slack_bot_token="x"), now=NOW,
                         collector_for=fakes.__getitem__, notifier=Recorder())
    assert out.status == "failed"


def test_daily_job_purge_failure_alone_is_warning(sessions, monkeypatch):
    _channel(sessions, "slack", "C1", "dev")
    fakes = {"slack": FakeCollector("slack", {"C1": 1})}

    def broken(*a, **k):
        raise RuntimeError("lock wait timeout")

    monkeypatch.setattr(jobs, "purge_expired_messages", broken)
    out = jobs.daily_job(sessions, Settings(**BASE, slack_bot_token="x"), now=NOW,
                         collector_for=fakes.__getitem__, notifier=Recorder())
    assert out.status == "warning" and "보관 기간 정리 실패" in out.summary
    no_platform = jobs.daily_job(sessions, Settings(**BASE), now=NOW,
                                 collector_for=fakes.__getitem__, notifier=Recorder())
    assert no_platform.status == "warning"


def test_digest_job_uses_as_of_for_period(sessions, monkeypatch):
    seen = {}

    def fake_run_digest(*a, now, **k):
        seen["now"] = now
        return DigestResult(date(2026, 12, 21), 1, None, 0)

    monkeypatch.setattr(jobs, "run_digest", fake_run_digest)
    first = datetime(2026, 12, 25, 7, 0, tzinfo=UTC)
    jobs.digest_job(sessions, Settings(**BASE), now=first + timedelta(hours=1), week_start=date(2026, 12, 21),
                    llm=FakeLLM([]), publisher=None, notifier=Recorder(), attempt=2, as_of=first)
    assert seen["now"] == first
    with sessions() as s:
        assert recent_runs(s)[0].started_at == (first + timedelta(hours=1)).replace(tzinfo=None)
