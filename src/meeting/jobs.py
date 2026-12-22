"""자동 실행 작업 (설계 5.6): 매일 수집·보관 기간 정리, 매주 주간 자료.

결과는 job_runs에 남기고, 실패하면 운영 채널로 알린다. 알림에 메시지 본문은 넣지 않는다.
"""
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from meeting.backup_check import backup_problem
from meeting.collectors.base import Collector
from meeting.db.tables import channels
from meeting.digest.runner import run_digest
from meeting.job_runs import DAILY, DIGEST, finish_run, start_run
from meeting.llm import LLMUnavailable
from meeting.messages import KST
from meeting.notify import Notifier
from meeting.retention import purge_expired_messages
from meeting.runner import run_collection

PREFIX = "[회의 자료]"


@dataclass
class JobOutcome:
    status: str  # ok | warning | deferred | failed
    summary: str


def configured_platforms(settings) -> list[str]:
    out = []
    if settings.slack_bot_token:
        out.append("slack")
    if settings.discord_bot_token and settings.discord_guild_id:
        out.append("discord")
    if settings.notion_reader_token:
        out.append("notion")
    return out


def make_collector(platform: str, settings) -> Collector:
    if platform == "slack":
        from meeting.collectors.slack import SlackCollector
        return SlackCollector.from_settings(settings)
    if platform == "discord":
        from meeting.collectors.discord import DiscordCollector
        return DiscordCollector.from_settings(settings)
    if platform == "notion":
        from meeting.collectors.notion import NotionCollector
        return NotionCollector.from_settings(settings)
    raise ValueError(f"지원하지 않는 플랫폼: {platform}")


def collect_platform(sessions: sessionmaker, collector: Collector, settings, now: datetime):
    return run_collection(
        sessions, collector, now=now, rescan_days=settings.rescan_days,
        initial_backfill_days=settings.initial_backfill_days,
        thread_followup_days=settings.thread_followup_days,
    )


def week_of(now: datetime) -> date:
    """한국 시간 기준으로 now가 속한 주의 월요일."""
    today = now.astimezone(KST).date()
    return today - timedelta(days=today.weekday())


def _channel_names(sessions: sessionmaker, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    with sessions() as s:
        return dict(s.execute(select(channels.c.id, channels.c.name).where(channels.c.id.in_(ids))).all())


def _record(sessions: sessionmaker, job: str, now: datetime):
    with sessions() as s:
        run_id = start_run(s, job, now)
    started = time.monotonic()

    def finish(outcome: JobOutcome) -> JobOutcome:
        ended = now + timedelta(seconds=time.monotonic() - started)
        with sessions() as s:
            finish_run(s, run_id, ended, outcome.status, outcome.summary)
        return outcome
    return finish


def daily_job(sessions: sessionmaker, settings, *, now: datetime,
              collector_for: Callable[[str], Collector], notifier: Notifier) -> JobOutcome:
    finish = _record(sessions, DAILY, now)
    platforms = configured_platforms(settings)
    parts, problems, failed = [], [], 0
    for platform in platforms:
        try:
            reports = collect_platform(sessions, collector_for(platform), settings, now)
        except Exception as e:
            failed += 1
            problems.append(f"{platform} 수집 실패: {e}")
            parts.append(f"{platform} 실패")
            continue
        errors = [r for r in reports if r.error]
        if reports and len(errors) == len(reports):  # 토큰 폐기 등으로 모든 채널이 실패
            failed += 1
        names = _channel_names(sessions, [r.channel_id for r in errors])
        problems += [f"{platform} '{names.get(r.channel_id, r.channel_id)}' 오류: {r.error}" for r in errors]
        saved = sum(r.saved for r in reports)
        extra = f", 오류 {len(errors)}" if errors else ""
        parts.append(f"{platform} 저장 {saved}건(채널 {len(reports)}개{extra})")
    if not platforms:
        parts.append("수집할 플랫폼 없음")
    try:
        purged = purge_expired_messages(sessions, now=now, days=settings.retention_days)
        parts.append(f"보관 기간 정리 {purged}건")
    except Exception as e:
        problems.append(f"보관 기간 정리 실패: {e}")
        parts.append("보관 기간 정리 실패")
    if settings.backup_dir:
        try:
            problem = backup_problem(settings.backup_dir, now)
        except OSError as e:
            problem = f"DB 백업 폴더를 확인할 수 없습니다: {e.strerror}"
        if problem:
            problems.append(problem)
            parts.append("백업 확인 필요")

    if platforms and failed >= len(platforms):
        status = "failed"
    elif problems:
        status = "warning"
    else:
        status = "ok"
    summary = ", ".join(parts)
    if problems:
        notifier.send(f"{PREFIX} 매일 수집 " + ("실패" if status == "failed" else "경고") + "\n"
                      + "\n".join(f"- {p}" for p in problems))
    return finish(JobOutcome(status, summary + ("\n" + "\n".join(problems) if problems else "")))


def digest_job(sessions: sessionmaker, settings, *, now: datetime, week_start: date | None,
               llm, publisher, notifier: Notifier, attempt: int = 1,
               as_of: datetime | None = None) -> JobOutcome:
    """as_of: 자료 기간의 끝. 재시도해도 첫 시도 시각까지의 대화로 만든다(실행 기록 시각은 now)."""
    finish = _record(sessions, DIGEST, now)
    label = f"{week_start} 주" if week_start else "이번 주"
    try:
        r = run_digest(sessions, llm, publisher, now=as_of or now, week_start=week_start,
                       max_chars=settings.digest_max_chars)
    except LLMUnavailable as e:
        limit = settings.digest_max_retries
        if attempt <= limit:
            notifier.send(f"{PREFIX} 사내 LLM 서버에 연결할 수 없어 주간 자료({label})를 미룹니다. "
                          f"{settings.digest_retry_minutes}분 뒤 다시 시도합니다 ({attempt}/{limit}회 재시도 예정).")
            return finish(JobOutcome("deferred", f"{label}: 사내 LLM 연결 실패, 재시도 {attempt}/{limit} 예정: {e}"))
        notifier.send(f"{PREFIX} 주간 자료({label}) 생성 실패: 사내 LLM 서버 재시도 {limit}회 모두 실패했습니다. "
                      "서버를 확인한 뒤 digest 명령으로 직접 실행하세요.")
        return finish(JobOutcome("failed", f"{label}: 사내 LLM 연결 실패, 재시도 {limit}회 모두 실패: {e}"))
    except Exception as e:
        notifier.send(f"{PREFIX} 주간 자료({label}) 생성 실패: {e}")
        return finish(JobOutcome("failed", f"{label}: {e}"))

    label = f"{r.week_start} 주"
    summary = f"{label}: 저장(id={r.digest_id}), Notion " + ("게시" if r.notion_page_id else "게시 안 함")
    if r.notion_page_id:
        notifier.send(f"{PREFIX} 주간 자료를 게시했습니다 ({label}).")
    if r.failed_threads:
        notifier.send(f"{PREFIX} 주간 자료({label})에서 요약하지 못한 스레드가 {r.failed_threads}건 있습니다.")
        return finish(JobOutcome("warning", f"{summary}, 요약 실패 스레드 {r.failed_threads}건"))
    return finish(JobOutcome("ok", summary))
