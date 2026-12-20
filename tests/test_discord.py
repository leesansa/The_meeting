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


# --- Task 2: 채널 메시지 ---
from datetime import timedelta  # noqa: E402

from meeting.collectors.discord import MessageContentIntentOff  # noqa: E402
from tests.discord_fake import user  # noqa: E402

OLDEST = datetime(2026, 12, 14, 0, 0, tzinfo=UTC)
KIM = user("7", "김민수")
LEE = user("42", "이지은")


def mid(at: datetime, n: int = 0) -> str:
    return str(snowflake_from_dt(at) + n)


def channel(fake, cid="10"):
    fake.add_channel(cid, "general")
    return cid


def test_collect_pages_through_more_than_100_messages_after_oldest():
    fake = FakeDiscord()
    cid = channel(fake)
    before = OLDEST - timedelta(hours=1)
    fake.add_message(cid, mid(before), KIM, "이전", at=before)
    for i in range(250):
        at = OLDEST + timedelta(minutes=i)
        fake.add_message(cid, mid(at), KIM, f"메시지 {i}", at=at)
    r = collector(fake).collect(cid, OLDEST, [])
    assert len(r.messages) == 250 and len({m.source_id for m in r.messages}) == 250
    first = [q for q in fake.requests if q.url.path.endswith(f"/channels/{cid}/messages")][0]
    assert first.url.params["after"] == str(snowflake_from_dt(OLDEST) - 1)


def test_skips_bots_webhooks_and_system_messages_keeps_inline_replies():
    fake = FakeDiscord()
    cid = channel(fake)
    at = OLDEST + timedelta(hours=1)
    fake.add_message(cid, mid(at, 1), KIM, "사람", at=at)
    fake.add_message(cid, mid(at, 2), LEE, "답장", at=at, type=19)
    fake.add_message(cid, mid(at, 3), user("9", "봇", bot=True), "봇", at=at)
    fake.add_message(cid, mid(at, 4), KIM, "웹후크", at=at, webhook=True)
    fake.add_message(cid, mid(at, 5), KIM, "", at=at, type=7)
    r = collector(fake).collect(cid, OLDEST, [])
    assert sorted(m.body for m in r.messages) == ["답장", "사람"]
    assert all(m.kind == "message" and m.thread_key == m.source_id for m in r.messages)


def test_mentions_attachments_permalink_and_edit_time():
    fake = FakeDiscord()
    cid = channel(fake)
    at = OLDEST + timedelta(hours=2)
    edited = at + timedelta(minutes=5)
    fake.add_message(cid, mid(at), KIM, "<@!42> 확인 <@42>", at=at, mentions=[LEE],
                     attachments=["a.png"], edited_at=edited)
    m = collector(fake).collect(cid, OLDEST, []).messages[0]
    assert m.body == "@이지은 확인 @이지은\n[첨부] a.png"
    assert m.permalink == f"https://discord.com/channels/G1/{cid}/{mid(at)}"
    assert m.edited_at == edited and m.created_at == at
    assert m.channel_external_id == cid and m.author_external_id == "7" and m.platform == "discord"


def test_user_profile_from_seen_author_without_extra_request():
    fake = FakeDiscord()
    cid = channel(fake)
    fake.add_message(cid, mid(OLDEST, 1), KIM, "안녕", at=OLDEST)
    c = collector(fake)
    c.collect(cid, OLDEST, [])
    p = c.user_profile("7")
    assert p.display_name == "김민수" and p.email is None
    assert fake.requested(r"/users/\w+") == 0


def test_user_profile_falls_back_to_username_then_id():
    fake = FakeDiscord()
    fake.users["8"] = user("8", "x", global_name=False)
    c = collector(fake)
    assert c.user_profile("8").display_name == "u8"
    assert c.user_profile("999").display_name == "999"


def test_intent_flag_off_raises_before_collecting():
    fake = FakeDiscord()
    cid = channel(fake)
    fake.add_message(cid, mid(OLDEST, 1), KIM, "", at=OLDEST)
    fake.message_content_intent = False
    with pytest.raises(MessageContentIntentOff, match="Message Content Intent"):
        collector(fake).collect(cid, OLDEST, [])
    assert fake.requested(rf"/channels/{cid}/messages") == 0


def test_empty_forwards_and_stickers_are_not_an_intent_error_and_get_a_body():
    fake = FakeDiscord()
    cid = channel(fake)
    for i in range(3):
        fake.add_message(cid, mid(OLDEST, i + 1), KIM, "", at=OLDEST,
                         extra={"message_snapshots": [{"message": {"content": f"전달 {i}"}}]})
    fake.add_message(cid, mid(OLDEST, 9), KIM, "", at=OLDEST, extra={"sticker_items": [{"name": "좋아요"}]})
    bodies = sorted(m.body for m in collector(fake).collect(cid, OLDEST, []).messages)
    assert bodies == ["[스티커] 좋아요", "[전달] 전달 0", "[전달] 전달 1", "[전달] 전달 2"]


def test_application_flags_requested_once_per_collector():
    fake = FakeDiscord()
    channel(fake, "10")
    channel(fake, "11")
    c = collector(fake)
    c.collect("10", OLDEST, [])
    c.collect("11", OLDEST, [])
    assert fake.requested(r"/applications/@me") == 1


def test_channel_turned_private_is_refused_without_collecting():
    fake = FakeDiscord()
    cid = channel(fake)
    fake.add_message(cid, mid(OLDEST, 1), KIM, "비밀", at=OLDEST)
    fake.make_private(cid)
    with pytest.raises(Exception, match="공개 채널이 아닙니다"):
        collector(fake).collect(cid, OLDEST, [])
    assert fake.requested(rf"/channels/{cid}/messages") == 0


# --- Task 3: 스레드 ---
def thread_setup(fake, cid="10"):
    """부모 메시지 M에서 시작한 공개 스레드 M (답글 2건)."""
    at = OLDEST + timedelta(hours=1)
    m = mid(at)
    fake.add_thread(m, cid)
    fake.add_message(cid, m, KIM, "배포 언제?", at=at, thread={"id": m})
    fake.add_message(m, mid(at, 1), KIM, "", at=at, type=21)
    fake.add_message(m, mid(at, 2), LEE, "수요일", at=at + timedelta(minutes=1))
    fake.add_message(m, mid(at, 3), KIM, "좋아요", at=at + timedelta(minutes=2))
    return m


def test_public_thread_replies_share_thread_key_with_starter_message():
    fake = FakeDiscord()
    cid = channel(fake)
    t = thread_setup(fake, cid)
    r = collector(fake).collect(cid, OLDEST, [])
    parent = [m for m in r.messages if m.kind == "message"]
    replies = [m for m in r.messages if m.kind == "reply"]
    assert [p.thread_key for p in parent] == [t]
    assert sorted(x.body for x in replies) == ["수요일", "좋아요"]
    assert all(x.thread_key == t and x.channel_external_id == cid for x in replies)
    assert replies[0].permalink.startswith(f"https://discord.com/channels/G1/{t}/")
    assert t in r.scanned_threads


def test_private_threads_are_never_requested():
    fake = FakeDiscord()
    cid = channel(fake)
    fake.add_thread("555", cid, private=True)
    fake.add_message("555", mid(OLDEST, 9), KIM, "비밀", at=OLDEST)
    r = collector(fake).collect(cid, OLDEST, [])
    assert fake.requested(r"/channels/555/messages") == 0 and r.messages == []


def test_archived_threads_scanned_until_older_than_oldest():
    fake = FakeDiscord()
    cid = channel(fake)
    fake.add_thread("601", cid, archived=True, archive_at=OLDEST + timedelta(days=1))
    fake.add_thread("602", cid, archived=True, archive_at=OLDEST - timedelta(days=1))
    fake.add_message("601", mid(OLDEST, 1), KIM, "새", at=OLDEST + timedelta(hours=1))
    r = collector(fake).collect(cid, OLDEST, [])
    assert fake.requested(r"/channels/601/messages") == 1
    assert fake.requested(r"/channels/602/messages") == 0
    assert [m.body for m in r.messages] == ["새"]


def test_follow_threads_are_rescanned():
    fake = FakeDiscord()
    cid = channel(fake)
    fake.add_thread("701", cid, archived=True, archive_at=OLDEST - timedelta(days=3))
    fake.add_message("701", mid(OLDEST, 1), LEE, "늦은 답글", at=OLDEST + timedelta(hours=1))
    r = collector(fake).collect(cid, OLDEST, ["701"])
    assert [m.body for m in r.messages] == ["늦은 답글"] and "701" in r.scanned_threads


def test_deleted_thread_counts_as_scanned_forbidden_thread_is_skipped():
    fake = FakeDiscord()
    cid = channel(fake)
    fake.add_thread("801", cid)
    fake.forbid("801")
    r = collector(fake).collect(cid, OLDEST, ["800", "801"])
    assert "800" in r.scanned_threads and "801" not in r.scanned_threads


def test_active_thread_list_requested_once_per_collector():
    fake = FakeDiscord()
    channel(fake, "10")
    channel(fake, "11")
    c = collector(fake)
    c.collect("10", OLDEST, [])
    c.collect("11", OLDEST, [])
    assert fake.requested(r"/guilds/G1/threads/active") == 1


def test_announcement_channel_threads_are_collected():
    fake = FakeDiscord()
    fake.add_channel("20", "notice", type=5)
    fake.add_thread("901", "20", type=10)
    fake.add_message("901", mid(OLDEST, 1), LEE, "공지 답글", at=OLDEST + timedelta(hours=1))
    r = collector(fake).collect("20", OLDEST, [])
    assert [m.body for m in r.messages] == ["공지 답글"] and "901" in r.scanned_threads
