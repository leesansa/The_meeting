import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import pytest
from slack_sdk.errors import SlackApiError

from meeting.collectors.slack import SlackCollector

FIX = Path(__file__).parent / "fixtures" / "slack"
OLDEST = datetime(2025, 12, 1, tzinfo=UTC)  # 1764547200


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class FakeSlackClient:
    def __init__(self):
        self.calls = defaultdict(list)

    def conversations_history(self, **kw):
        self.calls["conversations_history"].append(kw)
        return load("history_page2.json" if kw.get("cursor") == "page2" else "history_page1.json")

    def conversations_replies(self, **kw):
        self.calls["conversations_replies"].append(kw)
        return load(f"replies_{kw['ts']}.json")

    def users_info(self, **kw):
        self.calls["users_info"].append(kw)
        return load("users.json")[kw["user"]]

    def conversations_list(self, **kw):
        self.calls["conversations_list"].append(kw)
        pages = load("conversations_list.json")
        return pages[1] if kw.get("cursor") == "p2" else pages[0]


@pytest.fixture
def fake_client():
    return FakeSlackClient()


@pytest.fixture
def collector(fake_client):
    return SlackCollector(fake_client, "acme")


def test_collect_reads_all_pages_and_threads(collector):
    r = collector.collect("C1", OLDEST, follow_threads=[])
    kinds = sorted(m.kind for m in r.messages)
    assert kinds == ["message", "message", "message", "message", "reply", "reply", "reply"]  # thread_broadcast는 reply
    assert r.scanned_threads == {"1765000000.000100"}


def test_collect_skips_join_and_bot_messages(collector):
    bodies = [m.body for m in collector.collect("C1", OLDEST, []).messages]
    assert not any("has joined" in b for b in bodies)
    assert "배포 봇 알림" not in bodies


def test_message_fields(collector):
    m = next(m for m in collector.collect("C1", OLDEST, []).messages
             if m.source_id == "C1:1765000100.000200")
    assert m.kind == "reply"
    assert m.source_id.startswith("C1:")
    assert m.thread_key == "1765000000.000100"
    assert m.permalink == (
        "https://acme.slack.com/archives/C1/p1765000100000200"
        "?thread_ts=1765000000.000100&cid=C1"
    )
    assert m.created_at.tzinfo is not None
    assert m.author_external_id == "U2"


def test_edited_and_mentions(collector):
    msgs = {m.source_id: m for m in collector.collect("C1", OLDEST, []).messages}
    assert msgs["C1:1765000200.000300"].edited_at is not None
    assert "@이지은" in msgs["C1:1765000300.000400"].body


def test_follow_threads_fetches_old_thread_replies(collector):
    oldest = datetime.fromtimestamp(1764500000, UTC)
    r = collector.collect("C1", oldest, follow_threads=["1764000000.000900"])
    assert "1764000000.000900" in r.scanned_threads
    bodies = [m.body for m in r.messages]
    assert "최근 답글" in bodies
    assert "오래된 답글" not in bodies and "오래된 스레드" not in bodies


def test_missing_thread_is_not_treated_as_scanned(collector, fake_client):
    replies = fake_client.conversations_replies

    def fetch(**kw):
        if kw["ts"] == "missing":
            raise SlackApiError("missing", {"error": "thread_not_found"})
        return replies(**kw)

    fake_client.conversations_replies = fetch
    older = "1764000000.000900"
    result = collector.collect("C1", OLDEST, ["missing", older, older])
    assert result.scanned_threads == {"1765000000.000100", older}
    calls = fake_client.calls["conversations_replies"]
    assert len(calls) == 2
    assert all(c["inclusive"] and float(c["oldest"]) == OLDEST.timestamp() for c in calls)


def test_reply_permissions_error_still_fails_channel(collector, fake_client):
    def denied(**kw):
        raise SlackApiError("denied", {"error": "missing_scope"})

    fake_client.conversations_replies = denied
    with pytest.raises(SlackApiError, match="missing_scope"):
        collector.collect("C1", OLDEST, [])


def test_list_channels_public_only(collector, fake_client):
    assert [c.name for c in collector.list_channels()] == ["dev", "general"]
    assert fake_client.calls["conversations_list"][0]["types"] == "public_channel"


def test_user_profile_falls_back_to_real_name_and_caches(collector, fake_client):
    p = collector.user_profile("U2")
    assert (p.display_name, p.email) == ("이지은", "lee@x.com")
    collector.user_profile("U2")
    assert len(fake_client.calls["users_info"]) == 1
    assert collector.user_profile("U3").email is None


def test_history_is_inclusive_of_oldest(collector, fake_client):
    # 조회 시작 시각과 같은 메시지가 빠지면 삭제로 잘못 표시된다.
    collector.collect("C1", OLDEST, [])
    assert fake_client.calls["conversations_history"][0]["inclusive"] is True


def test_failed_user_lookup_falls_back_to_raw_id(collector, fake_client):
    def boom(**kw):
        raise SlackApiError("user_not_found", {"ok": False, "error": "user_not_found"})
    fake_client.users_info = boom
    p = collector.user_profile("UEXT")
    assert (p.external_id, p.display_name, p.email) == ("UEXT", "UEXT", None)
