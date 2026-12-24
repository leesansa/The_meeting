"""Slack 수집기. 공개 채널만 읽는다 (설계 5.1, 6장)."""
import re
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime

from slack_sdk.errors import SlackApiError

from meeting.domain import ChannelInfo, CollectResult, Message, UserProfile

KEEP_SUBTYPES = {None, "thread_broadcast", "file_share"}
_BAD_TOKEN = "MEETING_SLACK_BOT_TOKEN에 xoxb-로 시작하는 토큰이 그대로 들어갔는지 확인하세요."
LIST_HINTS = {
    "missing_scope": "Slack 앱의 Bot Token Scopes에 channels:read를 추가하고 앱을 다시 설치하세요.",
    "invalid_auth": _BAD_TOKEN, "not_authed": _BAD_TOKEN, "token_revoked": _BAD_TOKEN,
}
MENTION = re.compile(r"<@([A-Z0-9]+)(?:\|[^>]*)?>")


def _ts_to_dt(ts: str) -> datetime:
    return datetime.fromtimestamp(float(ts), UTC)


def _dt_to_ts(dt: datetime) -> str:
    return f"{dt.timestamp():.6f}"


class SlackCollector:
    platform = "slack"

    def __init__(self, client, workspace_domain: str):
        self._client = client
        self._domain = workspace_domain
        self._profiles: dict[str, UserProfile] = {}

    @classmethod
    def from_settings(cls, s) -> "SlackCollector":
        from slack_sdk import WebClient
        from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler

        client = WebClient(token=s.slack_bot_token)
        client.retry_handlers.append(RateLimitErrorRetryHandler(max_retry_count=5))
        return cls(client, s.slack_workspace_domain)

    def _pages(self, method, **kwargs) -> Iterator[dict]:
        cursor = None
        while True:
            resp = method(**kwargs, **({"cursor": cursor} if cursor else {}))
            yield resp
            cursor = (resp.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                return

    def list_channels(self) -> list[ChannelInfo]:
        try:
            return [ChannelInfo(c["id"], c["name"])
                    for page in self._pages(self._client.conversations_list,
                                            types="public_channel", exclude_archived=True, limit=200)
                    for c in page.get("channels", [])]
        except SlackApiError as e:
            code = e.response.get("error")
            raise RuntimeError(f"Slack 오류 {code}. {LIST_HINTS.get(code, '')}".strip()) from e

    def user_profile(self, external_id: str) -> UserProfile:
        if external_id not in self._profiles:
            try:
                user = self._client.users_info(user=external_id)["user"]
            except SlackApiError:
                # 외부(Slack Connect) 사용자 등 조회 실패: 채널 전체를 막지 않고 ID로 표시
                self._profiles[external_id] = UserProfile(external_id, external_id, None)
                return self._profiles[external_id]
            profile = user.get("profile") or {}
            name = profile.get("display_name") or user.get("real_name") or external_id
            self._profiles[external_id] = UserProfile(external_id, name, profile.get("email"))
        return self._profiles[external_id]

    def _keep(self, raw: dict) -> bool:
        return raw.get("subtype") in KEEP_SUBTYPES and not raw.get("bot_id") and "user" in raw

    def _permalink(self, channel: str, ts: str, thread_ts: str | None) -> str:
        url = f"https://{self._domain}.slack.com/archives/{channel}/p{ts.replace('.', '')}"
        if thread_ts and thread_ts != ts:
            url += f"?thread_ts={thread_ts}&cid={channel}"
        return url

    def _body(self, text: str) -> str:
        return MENTION.sub(lambda m: "@" + self.user_profile(m.group(1)).display_name, text or "")

    def _to_message(self, channel: str, raw: dict) -> Message:
        ts = raw["ts"]
        thread_ts = raw.get("thread_ts")
        edited = (raw.get("edited") or {}).get("ts")
        return Message(
            platform="slack",
            source_id=f"{channel}:{ts}",
            channel_external_id=channel,
            author_external_id=raw["user"],
            thread_key=thread_ts or ts,
            kind="reply" if thread_ts and thread_ts != ts else "message",
            body=self._body(raw.get("text", "")),
            permalink=self._permalink(channel, ts, thread_ts),
            raw=raw,
            created_at=_ts_to_dt(ts),
            edited_at=_ts_to_dt(edited) if edited else None,
        )

    def collect(self, channel_external_id: str, oldest: datetime,
                follow_threads: Sequence[str]) -> CollectResult:
        oldest_ts = _dt_to_ts(oldest)
        out: list[Message] = []
        threads: list[str] = []
        for page in self._pages(self._client.conversations_history,
                                channel=channel_external_id, oldest=oldest_ts,
                                inclusive=True, limit=200):
            for raw in page.get("messages", []):
                if raw.get("reply_count", 0) > 0:
                    threads.append(raw["ts"])
                if self._keep(raw):
                    out.append(self._to_message(channel_external_id, raw))
        scanned = set()
        for thread_ts in dict.fromkeys([*threads, *follow_threads]):
            try:
                for page in self._pages(self._client.conversations_replies,
                                        channel=channel_external_id, ts=thread_ts, limit=200,
                                        oldest=oldest_ts, inclusive=True):
                    for raw in page.get("messages", []):
                        if raw["ts"] == thread_ts or float(raw["ts"]) < float(oldest_ts):
                            continue
                        if self._keep(raw):
                            out.append(self._to_message(channel_external_id, raw))
            except SlackApiError as e:
                if e.response.get("error") != "thread_not_found":
                    raise
                continue  # 조회하지 못한 답글을 삭제로 판정하지 않는다.
            scanned.add(thread_ts)
        return CollectResult(messages=out, scanned_threads=scanned)
