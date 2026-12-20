from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from meeting.domain import ChannelInfo, CollectResult, Platform, UserProfile


class Collector(Protocol):
    platform: Platform

    def list_channels(self) -> list[ChannelInfo]: ...

    def collect(self, channel_external_id: str, oldest: datetime,
                follow_threads: Sequence[str]) -> CollectResult: ...

    def user_profile(self, external_id: str) -> UserProfile: ...
