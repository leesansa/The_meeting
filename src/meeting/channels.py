"""수집 채널 목록과 켜기/끄기. 새 채널은 기본값이 꺼짐(관리자가 명시적으로 켬)."""
from sqlalchemy import select, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from meeting.auth import Role, require_admin
from meeting.db.tables import channels
from meeting.domain import ChannelInfo, Platform


def sync_channels(session: Session, platform: Platform, infos: list[ChannelInfo]) -> None:
    if not infos:
        return
    stmt = insert(channels).values([
        dict(platform=platform, external_id=i.external_id, name=i.name[:200], enabled=False) for i in infos])
    session.execute(stmt.on_duplicate_key_update(name=stmt.inserted.name))


def enabled_channels(session: Session, platform: Platform) -> list[tuple[int, str]]:
    rows = session.execute(
        select(channels.c.id, channels.c.external_id)
        .where(channels.c.platform == platform, channels.c.enabled.is_(True))
        .order_by(channels.c.id)
    )
    return [tuple(r) for r in rows]


def apply_channel_toggle(session: Session, actor: tuple[int, Role], channel_id: int, *,
                         expected: bool, enabled: bool) -> bool:
    """화면에서 본 값(expected)이 DB와 같을 때만 바꾼다. 다른 관리자의 변경을 되돌리지 않기 위함."""
    require_admin(session, actor)
    result = session.execute(
        update(channels)
        .where(channels.c.id == channel_id, channels.c.enabled.is_(expected))
        .values(enabled=enabled)
    )
    return result.rowcount == 1
