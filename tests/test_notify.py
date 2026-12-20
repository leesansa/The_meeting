from slack_sdk.errors import SlackApiError

from meeting.config import Settings
from meeting.notify import LogNotifier, SlackNotifier, notifier_from_settings


class FakeSlack:
    def __init__(self, fail=False):
        self.posts, self.fail = [], fail

    def chat_postMessage(self, channel, text):
        if self.fail:
            raise SlackApiError("not_in_channel", {"ok": False, "error": "not_in_channel"})
        self.posts.append((channel, text))
        return {"ok": True}


class Recorder:
    def __init__(self):
        self.texts = []

    def send(self, text):
        self.texts.append(text)
        return True


def test_slack_notifier_posts_to_channel():
    client = FakeSlack()
    assert SlackNotifier(client, "C-OPS").send("실패 알림") is True
    assert client.posts == [("C-OPS", "실패 알림")]


def test_slack_notifier_failure_falls_back():
    fb = Recorder()
    assert SlackNotifier(FakeSlack(fail=True), "C-OPS", fallback=fb).send("실패 알림") is False
    assert len(fb.texts) == 1 and "알림 전송 실패" in fb.texts[0] and "실패 알림" in fb.texts[0]


def test_log_notifier_prints(capsys):
    assert LogNotifier().send("안녕") is True
    assert "[알림] 안녕" in capsys.readouterr().out


def test_notifier_from_settings():
    base = dict(database_url="x", _env_file=None)
    assert isinstance(notifier_from_settings(Settings(**base)), LogNotifier)
    assert isinstance(notifier_from_settings(Settings(**base, ops_slack_channel="C1")), LogNotifier)
    n = notifier_from_settings(Settings(**base, ops_slack_channel="C1", slack_bot_token="xoxb-test"))
    assert isinstance(n, SlackNotifier)
