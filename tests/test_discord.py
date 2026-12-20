from datetime import UTC, datetime

import pytest

from meeting.collectors.discord import DiscordAPI, DiscordCollector, snowflake_from_dt
from meeting.config import Settings
from tests.discord_fake import FakeDiscord


def collector(fake):
    return DiscordCollector(DiscordAPI(fake.client(), sleep=lambda s: None), "G1")


def test_snowflake_round_trip_boundary():
    at = datetime(2026, 12, 14, 0, 0, tzinfo=UTC)
    assert snowflake_from_dt(at) == (int(at.timestamp() * 1000) - 1420070400000) << 22


def test_list_channels_only_public_text_and_announcement():
    fake = FakeDiscord()
    fake.add_channel("10", "general")
    fake.add_channel("11", "notice", type=5)
    fake.add_channel("12", "secret", private=True)
    fake.add_channel("13", "voice", type=2)
    fake.add_channel("14", "forum", type=15)
    assert [c.name for c in collector(fake).list_channels()] == ["general", "notice"]


def test_rate_limited_request_waits_and_retries():
    fake = FakeDiscord()
    fake.add_channel("10", "general")
    fake.rate_limit_next(1, retry_after=0.5)
    slept = []
    c = DiscordCollector(DiscordAPI(fake.client(), sleep=slept.append), "G1")
    assert [x.name for x in c.list_channels()] == ["general"] and slept == [0.5]


def test_rate_limit_gives_up_after_max_retries():
    fake = FakeDiscord()
    fake.rate_limit_next(6)
    with pytest.raises(Exception):
        collector(fake).list_channels()


def test_bot_token_header_and_settings_required():
    fake = FakeDiscord()
    collector(fake).list_channels()
    assert fake.requests[0].headers["Authorization"] == "Bot test-token"
    with pytest.raises(ValueError, match="MEETING_DISCORD_BOT_TOKEN"):
        DiscordCollector.from_settings(Settings(database_url="x", _env_file=None))
