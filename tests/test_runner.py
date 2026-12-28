from datetime import UTC, datetime, timedelta

import pytest
from slack_sdk.errors import SlackApiError
from sqlalchemy import event, select

from meeting.channels import sync_channels
from meeting.db.tables import channels, collection_state
from meeting.domain import ChannelInfo, CollectResult, Message, UserProfile
from meeting.runner import run_collection

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)
KW = dict(rescan_days=7, initial_backfill_days=30, thread_followup_days=30)


def msg(source_id, created_at):
    return Message(
        platform="slack", source_id=source_id, channel_external_id=source_id.split(":")[0],
        author_external_id="U1", thread_key=None, kind="message", body=f"본문 {source_id}",
        permalink="https://acme.slack.com/x", raw={}, created_at=created_at, edited_at=None,
    )


def result_with(ids, at=NOW - timedelta(hours=1)):
    return CollectResult([msg(i, at) for i in ids], set())


class FakeCollector:
    platform = "slack"

    def __init__(self, plan):
        self.plan = plan
        self.calls = {}

    def collect(self, channel_external_id, oldest, follow_threads):
        self.calls[channel_external_id] = {"oldest": oldest, "follow": list(follow_threads)}
        r = self.plan[channel_external_id]
        if isinstance(r, Exception):
            raise r
        return r

    def user_profile(self, external_id):
        return UserProfile(external_id, "김민수", "kim@x.com")

    def list_channels(self):
        return []


def _setup(sessions, names, enabled=True):
    with sessions.begin() as s:
        sync_channels(s, "slack", [ChannelInfo(n, n.lower()) for n in names])
        if enabled:
            s.execute(channels.update().values(enabled=True))


def id_of(sessions, ext):
    with sessions() as s:
        return s.scalar(select(channels.c.id).where(channels.c.external_id == ext))


def state_of(sessions, ext):
    with sessions() as s:
        return s.execute(select(collection_state).where(
            collection_state.c.channel_id == id_of(sessions, ext))).mappings().first()


@pytest.fixture
def two_enabled_channels(sessions):
    _setup(sessions, ["C1", "C2"])


@pytest.fixture
def one_disabled_channel(sessions):
    _setup(sessions, ["C9"], enabled=False)


def test_first_run_backfills_and_sets_cursor(sessions, two_enabled_channels):
    fake = FakeCollector({"C1": result_with(["C1:1", "C1:2"]), "C2": result_with([])})
    reports = run_collection(sessions, fake, now=NOW, **KW)
    assert fake.calls["C1"]["oldest"] == NOW - timedelta(days=30)
    assert reports[0].saved == 2
    assert state_of(sessions, "C1")["cursor_value"] is not None


def test_quiet_channel_advances_only_after_success(sessions, two_enabled_channels):
    fake = FakeCollector({"C1": result_with(["C1:1"], NOW - timedelta(days=25)), "C2": result_with([])})
    run_collection(sessions, fake, now=NOW, **KW)
    fake.plan["C1"] = RuntimeError("offline")
    run_collection(sessions, fake, now=NOW + timedelta(days=9), **KW)
    fake.plan["C1"] = result_with([])
    later = NOW + timedelta(days=10)
    run_collection(sessions, fake, now=later, **KW)
    assert fake.calls["C1"]["oldest"] == NOW
    assert fake.calls["C2"]["oldest"] == later - timedelta(days=7)
    assert state_of(sessions, "C1")["cursor_value"] == later.isoformat()


def test_second_run_rescans_last_7_days_and_marks_deleted(sessions, two_enabled_channels):
    run_collection(sessions, FakeCollector({"C1": result_with(["C1:1", "C1:2"]),
                                            "C2": result_with([])}), now=NOW, **KW)
    fake = FakeCollector({"C1": result_with(["C1:1"]), "C2": result_with([])})
    later = NOW + timedelta(days=1)
    r = run_collection(sessions, fake, now=later, **KW)
    assert fake.calls["C1"]["oldest"] == later - timedelta(days=7)
    assert r[0].deleted == 1


def test_one_channel_failure_does_not_stop_others(sessions, two_enabled_channels):
    fake = FakeCollector({
        "C1": SlackApiError("not_in_channel", {"ok": False, "error": "not_in_channel"}),
        "C2": result_with(["C2:1"]),
    })
    reports = {r.channel_id: r for r in run_collection(sessions, fake, now=NOW, **KW)}
    assert "not_in_channel" in reports[id_of(sessions, "C1")].error
    assert reports[id_of(sessions, "C2")].saved == 1
    st = state_of(sessions, "C1")
    assert "not_in_channel" in st["last_error"] and st["cursor_value"] is None


def test_commit_failure_reports_channel_only_once(sessions, two_enabled_channels):
    def fail_commit(session):
        raise RuntimeError("commit failed")

    event.listen(sessions, "before_commit", fail_commit, once=True)
    fake = FakeCollector({"C1": result_with(["C1:1"]), "C2": result_with([])})
    first, second = run_collection(sessions, fake, now=NOW, **KW)
    assert first.saved == 0 and "commit failed" in first.error
    assert state_of(sessions, "C1")["cursor_value"] is None
    assert second.error is None


def test_disabled_channels_are_not_collected(sessions, one_disabled_channel):
    fake = FakeCollector({})
    assert run_collection(sessions, fake, now=NOW, **KW) == []
    assert fake.calls == {}


def test_collection_releases_connection_during_api_calls(sessions, two_enabled_channels):
    pool = sessions.kw["bind"].pool

    class Watching(FakeCollector):
        def collect(self, *args):
            assert pool.checkedout() == 0
            return super().collect(*args)

        def user_profile(self, external_id):
            assert pool.checkedout() == 0
            return super().user_profile(external_id)

    fake = Watching({"C1": result_with(["C1:1"]), "C2": result_with([])})
    assert all(r.error is None for r in run_collection(sessions, fake, now=NOW, **KW))
