"""운영 알림 (설계 5.6). 알림 전송이 실패해도 작업은 멈추지 않는다.

알림에는 플랫폼, 채널 이름, 오류, 건수만 넣고 메시지 본문은 넣지 않는다.
"""
from typing import Protocol


class Notifier(Protocol):
    def send(self, text: str) -> bool: ...


class LogNotifier:
    def send(self, text: str) -> bool:
        print(f"[알림] {text}", flush=True)
        return True


class SlackNotifier:
    def __init__(self, client, channel: str, *, fallback: Notifier | None = None):
        self._client, self._channel = client, channel
        self._fallback = fallback or LogNotifier()

    def send(self, text: str) -> bool:
        try:
            self._client.chat_postMessage(channel=self._channel, text=text)
            return True
        except Exception as e:  # 봇이 채널에 없거나 권한(chat:write)이 없어도 작업은 계속한다
            self._fallback.send(f"알림 전송 실패: {e}\n{text}")
            return False


def notifier_from_settings(settings) -> Notifier:
    if settings.ops_slack_channel and settings.slack_bot_token:
        from slack_sdk import WebClient
        return SlackNotifier(WebClient(token=settings.slack_bot_token), settings.ops_slack_channel)
    return LogNotifier()
