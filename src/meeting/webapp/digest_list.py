from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from meeting.db.tables import digests
from meeting.messages import to_kst


@dataclass(frozen=True)
class DigestRow:
    id: int
    week_start: date
    period_end_kst: datetime
    model: str
    notion_url: str | None
    content_md: str


def list_digests(session: Session, limit: int = 52) -> list[DigestRow]:
    rows = session.execute(
        select(digests.c.id, digests.c.week_start, digests.c.period_end, digests.c.model,
               digests.c.notion_page_id, digests.c.content_md)
        .order_by(digests.c.week_start.desc()).limit(limit)
    )
    return [
        DigestRow(r.id, r.week_start, to_kst(r.period_end), r.model,
                  f"https://www.notion.so/{r.notion_page_id.replace('-', '')}" if r.notion_page_id else None,
                  r.content_md)
        for r in rows
    ]
