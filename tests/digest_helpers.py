"""2단계 테스트 공통: 한 주치 메시지 넣기."""
import json
from datetime import UTC, datetime

from sqlalchemy import select, update

from meeting.channels import sync_channels
from meeting.db.tables import channels, messages
from meeting.domain import ChannelInfo, Message, UserProfile
from meeting.identity import ensure_identity
from meeting.messages import upsert_messages

# 2026-12-14(월) 00:00 KST ~ 2026-12-21(월) 00:00 KST
WEEK_START_UTC = datetime(2026, 12, 13, 15, 0, tzinfo=UTC)
WEEK_END_UTC = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 18, 7, 0, tzinfo=UTC)  # 금 16:00 KST


def good(text, ref):
    return json.dumps({"summary": {"text": text, "refs": [ref]}, "decisions": [],
                       "open_issues": [], "todos": []}, ensure_ascii=False)


def msg(sid, body, at, kind="message", thread_key=None, channel="C1"):
    return Message("slack", f"{channel}:{sid}", channel, "U", thread_key or sid, kind, body,
                   f"https://acme.slack.com/archives/{channel}/p{sid}", {}, at, None)


def setup_channel(session, ext="C1", name="dev"):
    sync_channels(session, "slack", [ChannelInfo(ext, name)])
    return session.scalar(select(channels.c.id).where(channels.c.external_id == ext))


def kim(session):
    return ensure_identity(session, "slack", UserProfile("U1", "김민수", "kim@x.com"))


def lee(session):
    return ensure_identity(session, "slack", UserProfile("U2", "이지은", "lee@x.com"))


def seed_week(session):
    """스레드 T1(부모+답글2)과 단독 메시지 S1. 모두 이번 주."""
    cid = setup_channel(session)
    k, l = kim(session), lee(session)
    d = lambda day, h: datetime(2026, 12, day, h, 0, tzinfo=UTC)
    upsert_messages(session, cid, [
        (msg("T1", "결제 모듈 배포 일정 공유합니다", d(15, 1)), k),
        (msg("R1", "수요일로 미룰까요?", d(15, 2), "reply", "T1"), l),
        (msg("R2", "네 수요일로 확정", d(15, 3), "reply", "T1"), k),
        (msg("S1", "디자인 시안 검토 부탁드려요", d(16, 1)), l),
    ])
    session.commit()


def mark_deleted(session, source_id):
    session.execute(update(messages).where(messages.c.source_id == source_id).values(deleted=True))
    session.commit()
