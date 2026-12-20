"""플랫폼에 상관없이 쓰는 공통 형식."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

Platform = Literal["slack", "discord", "notion"]
Kind = Literal["message", "reply", "comment", "page_edit"]


@dataclass(frozen=True)
class Message:
    platform: Platform
    source_id: str
    channel_external_id: str
    author_external_id: str
    thread_key: str | None
    kind: Kind
    body: str
    permalink: str
    raw: dict
    created_at: datetime  # tz-aware UTC
    edited_at: datetime | None


@dataclass(frozen=True)
class ChannelInfo:
    external_id: str
    name: str


@dataclass(frozen=True)
class UserProfile:
    external_id: str
    display_name: str
    email: str | None


@dataclass(frozen=True)
class CollectResult:
    messages: list[Message]
    scanned_threads: set[str] = field(default_factory=set)
