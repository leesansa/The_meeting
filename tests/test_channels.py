from sqlalchemy import select

from meeting.channels import enabled_channels, set_channel_enabled, sync_channels
from meeting.db.tables import channels
from meeting.domain import ChannelInfo


def test_new_channels_start_disabled_and_names_update(session):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    assert enabled_channels(session, "slack") == []
    cid = session.scalar(select(channels.c.id))
    set_channel_enabled(session, cid, True)
    sync_channels(session, "slack", [ChannelInfo("C1", "dev-renamed")])
    assert enabled_channels(session, "slack") == [(cid, "C1")]
    assert session.scalar(select(channels.c.name)) == "dev-renamed"
