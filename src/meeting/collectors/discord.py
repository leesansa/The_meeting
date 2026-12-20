"""Discord 수집기. 상주 봇 없이 REST API로 공개 채널과 공개 스레드만 읽는다 (설계 5.1, 6장)."""
import re
import time
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta
from typing import Any

import httpx

from meeting.domain import ChannelInfo, CollectResult, Message, UserProfile

API_BASE = "https://discord.com/api/v10"
DISCORD_EPOCH_MS = 1420070400000
VIEW_CHANNEL = 1 << 10
CHANNEL_TYPES = {0, 5}  # 텍스트, 공지
MESSAGE_TYPES = {0, 19}  # 일반, 답장 (스레드 시작 표시용 21은 제외)
PUBLIC_THREADS = {10, 11}  # 공지 스레드, 공개 스레드 (비공개 12는 제외)
MESSAGE_CONTENT_FLAGS = (1 << 18) | (1 << 19)  # GATEWAY_MESSAGE_CONTENT(_LIMITED)
PAGE = 100
MENTION = re.compile(r"<@!?(\d+)>")


class DiscordNotFound(RuntimeError):
    pass


class DiscordForbidden(RuntimeError):
    pass


class MessageContentIntentOff(RuntimeError):
    pass


class ChannelNotPublic(RuntimeError):
    pass


def snowflake_from_dt(dt: datetime) -> int:
    return (int(dt.timestamp() * 1000) - DISCORD_EPOCH_MS) << 22


def dt_from_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class DiscordAPI:
    def __init__(self, http: httpx.Client, sleep=time.sleep, max_retries: int = 5):
        self._http = http
        self._sleep = sleep
        self._max_retries = max_retries

    def get(self, path: str, **params) -> Any:
        for _ in range(self._max_retries + 1):
            resp = self._http.get(path, params=params or None)
            if resp.status_code == 429:
                try:
                    wait = float(resp.json().get("retry_after"))
                except (ValueError, TypeError, AttributeError):
                    wait = float(resp.headers.get("Retry-After", "1"))
                self._sleep(wait)
                continue
            if resp.status_code == 404:
                raise DiscordNotFound(f"{path}: {resp.text[:200]}")
            if resp.status_code == 403:
                raise DiscordForbidden(f"{path}: {resp.text[:200]}")
            resp.raise_for_status()
            return resp.json()
        raise RuntimeError(f"Discord 요청 제한이 계속되어 중단합니다: {path}")


def _is_public(channel: dict, guild_id: str, roles: dict[str, int],
               member_roles: tuple[str, ...] = ()) -> bool:
    """@everyone만 가진 사람, 또는 @everyone + 설정한 '전 직원' 역할 하나를 가진 사람이
    이 채널을 볼 수 있으면 공개로 본다. Discord의 계산 순서를 따른다:
    역할 기본 권한을 합침 → 채널의 @everyone deny/allow → 채널의 그 역할 deny/allow."""
    overwrites = {o.get("id"): (int(o.get("allow") or 0), int(o.get("deny") or 0))
                  for o in channel.get("permission_overwrites") or [] if o.get("type", 0) == 0}

    def can_view(extra: str | None) -> bool:
        perms = roles.get(guild_id, 0) | (roles.get(extra, 0) if extra else 0)
        for rid in (guild_id, extra):
            if rid and rid in overwrites:
                allow, deny = overwrites[rid]
                perms = (perms & ~deny) | allow
        return bool(perms & VIEW_CHANNEL)

    return any(can_view(r) for r in (None, *member_roles))


class DiscordCollector:
    platform = "discord"

    def __init__(self, api: DiscordAPI, guild_id: str, member_roles: tuple[str, ...] = ()):
        self._api = api
        self._guild = guild_id
        self._member_roles = member_roles
        self._roles: dict[str, int] | None = None
        self._profiles: dict[str, UserProfile] = {}
        self._active: list[dict] | None = None
        self._intent_ok = False

    @classmethod
    def from_settings(cls, s) -> "DiscordCollector":
        if not (s.discord_bot_token and s.discord_guild_id):
            raise ValueError("MEETING_DISCORD_BOT_TOKEN과 MEETING_DISCORD_GUILD_ID를 설정하세요")
        http = httpx.Client(base_url=API_BASE, headers={"Authorization": f"Bot {s.discord_bot_token}"},
                            timeout=30)
        return cls(DiscordAPI(http), s.discord_guild_id, s.discord_member_role_id_list)

    def _public(self, channel: dict) -> bool:
        if self._roles is None:  # 역할 목록은 수집기 하나에서 한 번만 받는다
            self._roles = {r["id"]: int(r.get("permissions") or 0)
                           for r in self._api.get(f"/guilds/{self._guild}/roles")}
        return _is_public(channel, self._guild, self._roles, self._member_roles)

    def list_channels(self) -> list[ChannelInfo]:
        return [ChannelInfo(c["id"], c["name"]) for c in self._api.get(f"/guilds/{self._guild}/channels")
                if c.get("type") in CHANNEL_TYPES and self._public(c)]

    def _remember(self, author: dict) -> UserProfile:
        p = UserProfile(author["id"], author.get("global_name") or author.get("username") or author["id"], None)
        self._profiles[p.external_id] = p
        return p

    def user_profile(self, external_id: str) -> UserProfile:
        if external_id not in self._profiles:
            try:
                self._remember(self._api.get(f"/users/{external_id}"))
            except (DiscordNotFound, DiscordForbidden, httpx.HTTPError):
                self._profiles[external_id] = UserProfile(external_id, external_id, None)
        return self._profiles[external_id]

    def _pages(self, channel_id: str, oldest: datetime) -> Iterator[dict]:
        after = snowflake_from_dt(oldest) - 1  # after는 그 ID를 빼므로, oldest 시각의 메시지도 받도록 하나 앞에서 시작
        while True:
            page = self._api.get(f"/channels/{channel_id}/messages", after=str(after), limit=PAGE)
            yield from page
            if len(page) < PAGE:
                return
            after = max(int(m["id"]) for m in page)

    @staticmethod
    def _keep(raw: dict) -> bool:
        return (raw.get("type") in MESSAGE_TYPES and not raw.get("webhook_id")
                and not (raw.get("author") or {}).get("bot"))

    def _body(self, raw: dict) -> str:
        names = {u["id"]: self._remember(u).display_name for u in raw.get("mentions") or []}
        text = MENTION.sub(lambda m: "@" + names.get(m.group(1), m.group(1)), raw.get("content") or "")
        forwarded = [f"[전달] {(s.get('message') or {}).get('content', '')}"
                     for s in raw.get("message_snapshots") or []]
        stickers = [f"[스티커] {x.get('name', '')}" for x in raw.get("sticker_items") or []]
        files = [f"[첨부] {a.get('filename', '')}" for a in raw.get("attachments") or []]
        return "\n".join(filter(None, [text, *forwarded, *stickers, *files]))

    def _to_message(self, parent_id: str, location_id: str, raw: dict, *, thread_key: str,
                    kind: str) -> Message:
        self._remember(raw["author"])
        edited = raw.get("edited_timestamp")
        return Message(
            platform="discord", source_id=raw["id"], channel_external_id=parent_id,
            author_external_id=raw["author"]["id"], thread_key=thread_key, kind=kind,
            body=self._body(raw),
            permalink=f"https://discord.com/channels/{self._guild}/{location_id}/{raw['id']}",
            raw=raw, created_at=dt_from_iso(raw["timestamp"]),
            edited_at=dt_from_iso(edited) if edited else None,
        )

    def _check_intent(self) -> None:
        """꺼져 있으면 본문이 빈 채로 와서 조용히 저장되므로, 수집 전에 앱 설정을 확인한다."""
        if self._intent_ok:
            return
        flags = int(self._api.get("/applications/@me").get("flags") or 0)
        if not flags & MESSAGE_CONTENT_FLAGS:
            raise MessageContentIntentOff(
                "봇의 Message Content Intent가 꺼져 있어 본문을 읽을 수 없습니다. "
                "Discord 개발자 포털의 Bot 메뉴에서 켜세요.")
        self._intent_ok = True

    def _check_public(self, channel_id: str) -> None:
        """켠 뒤에 비공개로 바뀐 채널은 수집하지 않는다(아무것도 지우지 않고 채널 오류로 남김)."""
        ch = self._api.get(f"/channels/{channel_id}")
        if ch.get("type") not in CHANNEL_TYPES or not self._public(ch):
            raise ChannelNotPublic(f"공개 채널이 아닙니다: #{ch.get('name', channel_id)}. 관리 화면에서 수집을 끄세요.")

    def _active_threads(self) -> list[dict]:
        if self._active is None:  # 길드 전체 목록이므로 수집기 하나에서 한 번만 받는다
            self._active = self._api.get(f"/guilds/{self._guild}/threads/active").get("threads", [])
        return self._active

    def _archived_threads(self, channel_id: str, oldest: datetime) -> Iterator[dict]:
        """보관된 공개 스레드를 최근 보관 순으로 넘긴다. API의 before는 "그 시각보다 이전"이라,
        같은 시각에 보관된 스레드가 페이지 경계에 걸치면 빠진다. 그래서 먼저 마지막 시각 + 1밀리초로
        다시 요청해 같은 시각의 나머지를 받고, 새 스레드가 없으면 그 시각을 넘어간다."""
        seen: set[str] = set()
        before: str | None = None
        inclusive_at: datetime | None = None  # +1밀리초로 다시 요청한 시각
        used: set[str] = set()
        while True:
            resp = self._api.get(f"/channels/{channel_id}/threads/archived/public", limit=PAGE,
                                 **({"before": before} if before else {}))
            threads = resp.get("threads", [])
            new = 0
            for t in threads:
                stamp = (t.get("thread_metadata") or {}).get("archive_timestamp")
                if stamp and dt_from_iso(stamp) < oldest:
                    return
                if t["id"] in seen:
                    continue
                seen.add(t["id"])
                new += 1
                yield t
            if not resp.get("has_more") or not threads:
                return
            last = dt_from_iso(threads[-1]["thread_metadata"]["archive_timestamp"])
            if new and last != inclusive_at:
                inclusive_at = last
                before = (last + timedelta(milliseconds=1)).isoformat()
            else:
                before = last.isoformat()
            if before in used:  # 같은 요청을 다시 보내게 되면 끝 (비정상 응답 방어)
                return
            used.add(before)

    def _threads_to_scan(self, channel_id: str, oldest: datetime, follow: Sequence[str]) -> list[str]:
        ids: list[str] = []
        for t in [*(t for t in self._active_threads() if t.get("parent_id") == channel_id),
                  *self._archived_threads(channel_id, oldest)]:
            if t.get("type") in PUBLIC_THREADS and t["id"] not in ids:
                ids.append(t["id"])
        ids += [t for t in follow if t not in ids]
        return ids

    def collect(self, channel_external_id: str, oldest: datetime,
                follow_threads: Sequence[str]) -> CollectResult:
        cid = channel_external_id
        self._check_intent()
        self._check_public(cid)
        kept = [(cid, r) for r in self._pages(cid, oldest) if self._keep(r)]
        scanned: set[str] = set()
        for tid in self._threads_to_scan(cid, oldest, follow_threads):
            try:
                kept += [(tid, r) for r in self._pages(tid, oldest) if self._keep(r)]
            except DiscordNotFound:
                scanned.add(tid)  # 스레드가 지워짐: 저장된 답글을 삭제로 표시하게 한다
                continue
            except DiscordForbidden:
                continue  # 권한이 사라짐: 아무것도 지우지 않는다
            scanned.add(tid)
        out = [self._to_message(cid, loc, r, thread_key=r["id"] if loc == cid else loc,
                                kind="message" if loc == cid else "reply")
               for loc, r in kept]
        return CollectResult(messages=out, scanned_threads=scanned)
