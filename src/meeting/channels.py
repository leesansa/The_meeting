"""수집 채널 목록과 켜기/끄기. 새 채널은 기본값이 꺼짐(관리자가 명시적으로 켬)."""
from sqlalchemy import select, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from meeting.db.tables import channels
from meeting.domain import ChannelInfo, Platform


def sync_channels(session: Session, platform: Platform, infos: list[ChannelInfo]) -> None:
    for info in infos:
        stmt = insert(channels).values(
            platform=platform, external_id=info.external_id, name=info.name[:200], enabled=False,
        ).on_duplicate_key_update(name=info.name[:200])
        session.execute(stmt)


def set_channel_enabled(session: Session, channel_id: int, enabled: bool) -> None:
    session.execute(update(channels).where(channels.c.id == channel_id).values(enabled=enabled))


def enabled_channels(session: Session, platform: Platform) -> list[tuple[int, str]]:
    rows = session.execute(
        select(channels.c.id, channels.c.external_id)
        .where(channels.c.platform == platform, channels.c.enabled.is_(True))
        .order_by(channels.c.id)
    )
    return [tuple(r) for r in rows]
