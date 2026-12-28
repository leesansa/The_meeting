"""수집 실행기: 채널별로 수집 → 인물 통합 → 저장 → 삭제 표시 → 커서 갱신."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy import select

from meeting.channels import enabled_channels
from meeting.collectors.base import Collector
from meeting.db.tables import collection_state
from meeting.identity import ensure_identity
from meeting.messages import mark_missing_deleted, recent_thread_keys, to_utc_naive, upsert_messages


@dataclass
class ChannelReport:
    channel_id: int
    saved: int = 0
    deleted: int = 0
    error: str | None = None


def _read_cursor(session: Session, channel_id: int) -> datetime | None:
    value = session.scalar(
        select(collection_state.c.cursor_value).where(collection_state.c.channel_id == channel_id)
    )
    return datetime.fromisoformat(value) if value else None


def _write_state(session: Session, channel_id: int, now: datetime, error: str | None) -> None:
    values = {"last_run_at": to_utc_naive(now), "last_error": error}
    if error is None:
        values["cursor_value"] = now.isoformat()
    stmt = insert(collection_state).values(channel_id=channel_id, **values)
    session.execute(stmt.on_duplicate_key_update(**values))


def _collect_channel(sessions: sessionmaker, collector: Collector, channel_id: int, external_id: str,
                     *, now: datetime, rescan_days: int, initial_backfill_days: int,
                     thread_followup_days: int) -> ChannelReport:
    with sessions() as session:
        cursor = _read_cursor(session, channel_id)
        follow = recent_thread_keys(session, channel_id, now - timedelta(days=thread_followup_days))
    rescan_from = now - timedelta(days=rescan_days)
    oldest = min(cursor, rescan_from) if cursor else now - timedelta(days=initial_backfill_days)

    result = collector.collect(external_id, oldest, follow)
    authors = dict.fromkeys(m.author_external_id for m in result.messages)
    profiles = {uid: collector.user_profile(uid) for uid in authors}

    with sessions.begin() as session:
        identity_ids = {uid: ensure_identity(session, collector.platform, profile)
                        for uid, profile in profiles.items()}
        rows = [(m, identity_ids[m.author_external_id]) for m in result.messages]
        saved = upsert_messages(session, channel_id, rows)
        deleted = mark_missing_deleted(session, channel_id, oldest,
                                       {m.source_id for m in result.messages}, result.scanned_threads)
        _write_state(session, channel_id, now, None)
    return ChannelReport(channel_id, saved=saved, deleted=deleted)


def run_collection(sessions: sessionmaker, collector: Collector, *, now: datetime,
                   rescan_days: int, initial_backfill_days: int,
                   thread_followup_days: int) -> list[ChannelReport]:
    with sessions() as s:
        targets = enabled_channels(s, collector.platform)

    reports = []
    for channel_id, external_id in targets:
        try:
            report = _collect_channel(
                sessions, collector, channel_id, external_id, now=now, rescan_days=rescan_days,
                initial_backfill_days=initial_backfill_days,
                thread_followup_days=thread_followup_days,
            )
        except Exception as e:  # 채널 하나의 실패가 나머지를 막지 않게 한다
            error = f"{type(e).__name__}: {e}"
            with sessions.begin() as s:
                _write_state(s, channel_id, now, error)
            report = ChannelReport(channel_id, error=error)
        reports.append(report)
    return reports
