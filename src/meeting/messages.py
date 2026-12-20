"""메시지 저장, 삭제 표시, 검색 (설계 5.1, 5.5)."""
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from meeting.db.tables import channels, identities, messages, people
from meeting.domain import Message

KST = ZoneInfo("Asia/Seoul")
_BOOLEAN_OPERATORS = re.compile(r'[+\-<>()~*"@]')


def to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("timezone-aware datetime required")
    return dt.astimezone(UTC).replace(tzinfo=None)


def upsert_messages(session: Session, channel_id: int, rows: list[tuple[Message, int]]) -> int:
    for m, identity_id in rows:
        stmt = insert(messages).values(
            platform=m.platform, source_id=m.source_id, channel_id=channel_id,
            identity_id=identity_id, thread_key=m.thread_key, kind=m.kind, body=m.body,
            permalink=m.permalink, raw=m.raw, created_at=to_utc_naive(m.created_at),
            edited_at=to_utc_naive(m.edited_at) if m.edited_at else None, deleted=False,
        )
        stmt = stmt.on_duplicate_key_update(
            body=stmt.inserted.body, edited_at=stmt.inserted.edited_at, raw=stmt.inserted.raw,
            permalink=stmt.inserted.permalink, deleted=False,
        )
        session.execute(stmt)
    return len(rows)


def mark_missing_deleted(session: Session, channel_id: int, since: datetime,
                         seen_source_ids: set[str], scanned_threads: set[str]) -> int:
    scope = messages.c.kind == "message"
    if scanned_threads:
        scope = or_(scope, and_(messages.c.kind == "reply",
                                messages.c.thread_key.in_(scanned_threads)))
    cond = [
        messages.c.channel_id == channel_id,
        messages.c.created_at >= to_utc_naive(since),
        messages.c.deleted.is_(False),
        scope,
    ]
    if seen_source_ids:
        cond.append(messages.c.source_id.not_in(seen_source_ids))
    result = session.execute(update(messages).where(*cond).values(deleted=True))
    return result.rowcount


def recent_thread_keys(session: Session, channel_id: int, since: datetime) -> list[str]:
    rows = session.execute(
        select(messages.c.thread_key).distinct().where(
            messages.c.channel_id == channel_id,
            messages.c.kind == "reply",
            messages.c.created_at >= to_utc_naive(since),
        )
    )
    return [r[0] for r in rows if r[0]]


@dataclass(frozen=True)
class MessageRow:
    id: int
    created_at_kst: datetime
    platform: str
    channel_name: str
    author_name: str
    body: str
    permalink: str


def _keyword_conditions(keyword: str) -> list:
    """2글자 이상 단어는 ngram 전문 검색(AND), 1글자 단어는 LIKE(AND)."""
    conds = []
    long_terms = []
    for raw in keyword.split():
        term = _BOOLEAN_OPERATORS.sub("", raw)
        if not term:
            continue
        if len(term) >= 2:
            long_terms.append(f'+"{term}"')
        else:
            escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            conds.append(messages.c.body.like(f"%{escaped}%", escape="\\"))
    if long_terms:
        conds.append(
            text("MATCH(messages.body) AGAINST(:ft_query IN BOOLEAN MODE)")
            .bindparams(ft_query=" ".join(long_terms))
        )
    return conds


def _kst_day_start_utc(d: date) -> datetime:
    return to_utc_naive(datetime.combine(d, time.min, tzinfo=KST))


def search_messages(session: Session, *, person_id: int | None = None,
                    start: date | None = None, end: date | None = None,
                    channel_ids: list[int] | None = None,
                    platforms: list[str] | None = None,
                    keyword: str | None = None, limit: int = 500) -> list[MessageRow]:
    author = func.coalesce(people.c.name, identities.c.display_name, identities.c.external_id)
    stmt = (
        select(messages.c.id, messages.c.created_at, messages.c.platform, channels.c.name,
               author, messages.c.body, messages.c.permalink)
        .join(channels, channels.c.id == messages.c.channel_id)
        .join(identities, identities.c.id == messages.c.identity_id)
        .outerjoin(people, people.c.id == identities.c.person_id)
        .where(messages.c.deleted.is_(False))
    )
    if person_id is not None:
        stmt = stmt.where(identities.c.person_id == person_id)
    if start is not None:
        stmt = stmt.where(messages.c.created_at >= _kst_day_start_utc(start))
    if end is not None:
        stmt = stmt.where(messages.c.created_at < _kst_day_start_utc(end + timedelta(days=1)))
    if channel_ids:
        stmt = stmt.where(messages.c.channel_id.in_(channel_ids))
    if platforms:
        stmt = stmt.where(messages.c.platform.in_(platforms))
    if keyword:
        stmt = stmt.where(*_keyword_conditions(keyword))
    stmt = stmt.order_by(messages.c.created_at.desc(), messages.c.id.desc()).limit(limit)
    return [
        MessageRow(
            id=r[0],
            created_at_kst=r[1].replace(tzinfo=UTC).astimezone(KST),
            platform=r[2], channel_name=r[3], author_name=r[4], body=r[5], permalink=r[6],
        )
        for r in session.execute(stmt)
    ]
