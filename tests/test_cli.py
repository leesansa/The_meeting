import meeting.__main__ as cli
from meeting.runner import ChannelReport


def _patch(monkeypatch, reports):
    monkeypatch.setattr(cli, "_collector", lambda platform, settings: object())
    monkeypatch.setattr(cli, "_sessions", lambda settings: None)
    monkeypatch.setattr(cli, "_settings", lambda: None)
    monkeypatch.setattr(cli, "_run", lambda sessions, collector, settings: reports)


def test_collect_exit_code_is_1_when_any_channel_failed(monkeypatch, capsys):
    _patch(monkeypatch, [ChannelReport(1, saved=3), ChannelReport(2, error="SlackApiError: not_in_channel")])
    assert cli.main(["collect", "slack"]) == 1
    out = capsys.readouterr().out
    assert "not_in_channel" in out and "saved=3" in out


def test_collect_exit_code_is_0_when_all_ok(monkeypatch):
    _patch(monkeypatch, [ChannelReport(1, saved=3)])
    assert cli.main(["collect", "slack"]) == 0
