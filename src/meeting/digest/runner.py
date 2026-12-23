"""주간 회의 자료 생성 실행기 (설계 5.4)."""
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session, sessionmaker

from meeting.db.tables import channels, digests, messages
from meeting.digest.notion import NotionPublisher
from meeting.digest.render import (ChannelActivity, Digest, digest_title, render_markdown,
                                   render_notion_blocks)
from meeting.digest.summarize import summarize_thread
from meeting.digest.threads import load_threads
from meeting.digest.topics import group_topics
from meeting.llm import LLMClient
from meeting.messages import KST, to_utc_naive


def week_of(now: datetime) -> date:
    """한국 시간 기준으로 now가 속한 주의 월요일."""
    today = now.astimezone(KST).date()
    return today - timedelta(days=today.weekday())


def week_bounds(now: datetime, week_start: date | None = None) -> tuple[date, datetime, datetime]:
    """(주 시작 월요일, 시작 UTC, 끝 UTC). 끝은 다음 월요일 00:00 KST와 now 중 이른 쪽."""
    if week_start is None:
        week_start = week_of(now)
    elif week_start.weekday() != 0:
        raise ValueError(f"--week에는 월요일 날짜를 주세요: {week_start}")
    elif week_start > now.astimezone(KST).date():
        raise ValueError(f"--week에 아직 오지 않은 주를 줄 수 없습니다: {week_start}")
    start = datetime.combine(week_start, time.min, tzinfo=KST).astimezone(UTC)
    end = min(now.astimezone(UTC), start + timedelta(days=7))
    return week_start, start, end


def _activity(session: Session, start: datetime, end: datetime) -> list[ChannelActivity]:
    rows = session.execute(
        select(messages.c.platform, channels.c.name, func.count(), func.count(messages.c.identity_id.distinct()))
        .join(channels, channels.c.id == messages.c.channel_id)
        .where(messages.c.deleted.is_(False),
               messages.c.created_at >= to_utc_naive(start), messages.c.created_at < to_utc_naive(end))
        .group_by(messages.c.platform, channels.c.name)
    )
    return [ChannelActivity(p, n, c, u) for p, n, c, u in rows]


def generate_digest(session: Session, llm: LLMClient, *, week_start: date | None, now: datetime,
                    max_chars: int) -> tuple[Digest, dict[str, str]]:
    ws, start, end = week_bounds(now, week_start)
    threads = load_threads(session, start, end)
    activity = _activity(session, start, end)
    # LLM 작업은 몇 시간 걸릴 수 있다. DB 트랜잭션과 연결을 그동안 붙잡지 않도록 먼저 돌려준다.
    session.rollback()
    links = {m.ref: m.permalink for t in threads for m in t.messages}
    summaries, failed = [], 0
    for t in threads:
        s = summarize_thread(llm, t, max_chars)
        if s is None:
            failed += 1
        else:
            summaries.append(s)
    topics = group_topics(llm, summaries, max_chars)
    digest = Digest(ws, start.astimezone(KST), end.astimezone(KST), topics, summaries,
                    activity, failed, llm.model)
    return digest, links


@dataclass
class DigestResult:
    week_start: date
    digest_id: int
    notion_page_id: str | None
    failed_threads: int


def run_digest(sessions: sessionmaker, llm: LLMClient, publisher: NotionPublisher | None, *,
               now: datetime, week_start: date | None, max_chars: int) -> DigestResult:
    llm.check()  # 사내 LLM이 꺼져 있으면 여기서 멈춘다. 외부 API로 대신 보내지 않는다.
    with sessions() as s:
        digest, links = generate_digest(s, llm, week_start=week_start, now=now, max_chars=max_chars)

    stamp = to_utc_naive(now)
    with sessions.begin() as s:
        stmt = insert(digests).values(
            week_start=digest.week_start, period_end=to_utc_naive(digest.period_end_kst),
            content_md=render_markdown(digest, links), model=digest.model,
            created_at=stamp, updated_at=stamp,
        )
        s.execute(stmt.on_duplicate_key_update(
            period_end=stmt.inserted.period_end, content_md=stmt.inserted.content_md,
            model=stmt.inserted.model, updated_at=stmt.inserted.updated_at,
        ))
        row = s.execute(select(digests.c.id, digests.c.notion_page_id)
                        .where(digests.c.week_start == digest.week_start)).one()

    def save_page_id(pid: str) -> None:
        with sessions.begin() as s:
            s.execute(digests.update().where(digests.c.id == row.id).values(notion_page_id=pid))

    page_id = row.notion_page_id
    if publisher is not None:
        page_id = publisher.publish(digest_title(digest), digest.week_start,
                                    render_notion_blocks(digest, links), row.notion_page_id,
                                    on_created=save_page_id)
        save_page_id(page_id)
    return DigestResult(digest.week_start, row.id, page_id, digest.failed_threads)
