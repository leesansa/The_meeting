import meeting.__main__ as cli
from meeting.runner import ChannelReport


def _patch(monkeypatch, reports):
    monkeypatch.setattr(cli, "make_collector", lambda platform, settings: object())
    monkeypatch.setattr(cli, "_sessions", lambda settings: None)
    monkeypatch.setattr(cli, "get_settings", lambda: None)
    monkeypatch.setattr(cli, "collect_platform", lambda sessions, collector, settings, now: reports)


def test_collect_exit_code_is_1_when_any_channel_failed(monkeypatch, capsys):
    _patch(monkeypatch, [ChannelReport(1, saved=3), ChannelReport(2, error="SlackApiError: not_in_channel")])
    assert cli.main(["collect", "slack"]) == 1
    out = capsys.readouterr().out
    assert "not_in_channel" in out and "saved=3" in out


def test_collect_exit_code_is_0_when_all_ok(monkeypatch):
    _patch(monkeypatch, [ChannelReport(1, saved=3)])
    assert cli.main(["collect", "slack"]) == 0


def test_digest_exit_code_is_1_when_llm_down(monkeypatch, capsys):
    from meeting.llm import LLMUnavailable

    def down(*a, **kw):
        raise LLMUnavailable("사내 LLM 서버에 연결할 수 없습니다 (http://llm:8000/v1)")
    monkeypatch.setattr(cli, "get_settings", lambda: None)
    monkeypatch.setattr(cli, "_sessions", lambda settings: None)
    monkeypatch.setattr(cli, "_run_digest", down)
    assert cli.main(["digest"]) == 1
    assert "주간 자료 생성을 미룹니다" in capsys.readouterr().out


def test_collect_discord_uses_discord_collector(monkeypatch):
    seen = []
    _patch(monkeypatch, [ChannelReport(1, saved=1)])
    monkeypatch.setattr(cli, "make_collector", lambda platform, settings: seen.append(platform) or object())
    assert cli.main(["collect", "discord"]) == 0 and seen == ["discord"]


def test_collector_factory_builds_discord_collector():
    from meeting.collectors.discord import DiscordCollector
    from meeting.config import Settings
    s = Settings(database_url="x", discord_bot_token="t", discord_guild_id="G1", _env_file=None)
    assert isinstance(cli.make_collector("discord", s), DiscordCollector)


def test_collect_notion_uses_notion_collector(monkeypatch):
    seen = []
    _patch(monkeypatch, [ChannelReport(1, saved=1)])
    monkeypatch.setattr(cli, "make_collector", lambda platform, settings: seen.append(platform) or object())
    assert cli.main(["collect", "notion"]) == 0 and seen == ["notion"]


def test_collector_factory_builds_notion_collector():
    from meeting.collectors.notion import NotionCollector
    from meeting.config import Settings
    s = Settings(database_url="x", notion_reader_token="t", _env_file=None)
    assert isinstance(cli.make_collector("notion", s), NotionCollector)


def test_cli_daily_runs_job(monkeypatch):
    from meeting import jobs
    from meeting.config import Settings

    monkeypatch.setattr(cli, "get_settings", lambda: Settings(database_url="x", _env_file=None))
    monkeypatch.setattr(cli, "_sessions", lambda settings: None)
    outcomes = iter([jobs.JobOutcome("ok", "s"), jobs.JobOutcome("warning", "w")])
    seen = []

    def fake_daily(sessions, settings, *, now, collector_for, notifier):
        seen.append(now)
        return next(outcomes)

    monkeypatch.setattr(jobs, "daily_job", fake_daily)
    assert cli.main(["daily"]) == 0
    assert cli.main(["daily"]) == 1
    assert len(seen) == 2
