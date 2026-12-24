import pytest
from sqlalchemy import select

from meeting.channels import apply_channel_toggle, enabled_channels, sync_channels
from meeting.db.tables import channels, people
from meeting.domain import ChannelInfo


def test_new_channels_start_disabled_and_names_update(session, boss_admin):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    assert enabled_channels(session, "slack") == []
    cid = session.scalar(select(channels.c.id))
    apply_channel_toggle(session, boss_admin, cid, expected=False, enabled=True)
    sync_channels(session, "slack", [ChannelInfo("C1", "dev-renamed")])
    assert enabled_channels(session, "slack") == [(cid, "C1")]
    assert session.scalar(select(channels.c.name)) == "dev-renamed"


def test_revoked_admin_cannot_enable_channel(session, boss_admin):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    cid = session.scalar(select(channels.c.id))
    session.execute(people.update().values(role="none"))
    with pytest.raises(PermissionError):
        apply_channel_toggle(session, boss_admin, cid, expected=False, enabled=True)
    assert enabled_channels(session, "slack") == []


def test_stale_channel_toggle_is_not_applied(session, boss_admin):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    cid = session.scalar(select(channels.c.id))
    apply_channel_toggle(session, boss_admin, cid, expected=False, enabled=True)            # 다른 관리자가 켬
    assert apply_channel_toggle(session, boss_admin, cid, expected=False, enabled=False) is False
    assert enabled_channels(session, "slack") == [(cid, "C1")]
    assert apply_channel_toggle(session, boss_admin, cid, expected=True, enabled=False) is True
    assert enabled_channels(session, "slack") == []
