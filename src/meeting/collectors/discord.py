"""Discord 수집기. 상주 봇 없이 REST API로 공개 채널과 공개 스레드만 읽는다 (설계 5.1, 6장)."""
import time
from datetime import datetime
from typing import Any

import httpx

from meeting.domain import ChannelInfo, UserProfile

API_BASE = "https://discord.com/api/v10"
DISCORD_EPOCH_MS = 1420070400000
VIEW_CHANNEL = 1 << 10
CHANNEL_TYPES = {0, 5}  # 텍스트, 공지


class DiscordNotFound(RuntimeError):
    pass


class DiscordForbidden(RuntimeError):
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


def _is_public(channel: dict, guild_id: str) -> bool:
    for o in channel.get("permission_overwrites") or []:
        if o.get("id") == guild_id and int(o.get("deny") or 0) & VIEW_CHANNEL:
            return False
    return True


class DiscordCollector:
    platform = "discord"

    def __init__(self, api: DiscordAPI, guild_id: str):
        self._api = api
        self._guild = guild_id
        self._profiles: dict[str, UserProfile] = {}

    @classmethod
    def from_settings(cls, s) -> "DiscordCollector":
        if not (s.discord_bot_token and s.discord_guild_id):
            raise ValueError("MEETING_DISCORD_BOT_TOKEN과 MEETING_DISCORD_GUILD_ID를 설정하세요")
        http = httpx.Client(base_url=API_BASE, headers={"Authorization": f"Bot {s.discord_bot_token}"},
                            timeout=30)
        return cls(DiscordAPI(http), s.discord_guild_id)

    def list_channels(self) -> list[ChannelInfo]:
        return [ChannelInfo(c["id"], c["name"]) for c in self._api.get(f"/guilds/{self._guild}/channels")
                if c.get("type") in CHANNEL_TYPES and _is_public(c, self._guild)]
