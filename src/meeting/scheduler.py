"""스케줄러 (설계 5.6): 한국 시간 cron으로 매일 작업과 주간 작업을 돌린다.

컨테이너 시간대와 상관없이 Asia/Seoul 기준이다. 스케줄러는 1개만 띄운다.
"""
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.base import BaseScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from meeting.jobs import JobOutcome, week_of

KST = ZoneInfo("Asia/Seoul")
JOB_OPTS = dict(max_instances=1, coalesce=True, misfire_grace_time=3600, replace_existing=True)


def schedule_retry(scheduler: BaseScheduler, settings, func: Callable, *, week_start: date,
                   attempt: int, now: datetime) -> None:
    scheduler.add_job(func, DateTrigger(run_date=now + timedelta(minutes=settings.digest_retry_minutes)),
                      args=(week_start, attempt), id="digest-retry", **JOB_OPTS)


def build_scheduler(settings, *, run_daily: Callable[[], object],
                    run_digest: Callable[[date, int], JobOutcome],
                    scheduler: BaseScheduler | None = None,
                    now_fn: Callable[[], datetime] = lambda: datetime.now(UTC)) -> BaseScheduler:
    if scheduler is None:
        from apscheduler.schedulers.blocking import BlockingScheduler
        scheduler = BlockingScheduler(timezone=KST)

    def digest_attempt(week_start: date, attempt: int) -> None:
        outcome = run_digest(week_start, attempt)
        if outcome.status == "deferred":
            # 재시도는 처음 실행한 주를 그대로 쓴다 (토요일에 재시도해도 이번 주 자료).
            schedule_retry(scheduler, settings, digest_attempt, week_start=week_start,
                           attempt=attempt + 1, now=now_fn())

    def weekly() -> None:
        digest_attempt(week_of(now_fn()), 1)

    scheduler.add_job(run_daily, CronTrigger.from_crontab(settings.schedule_collect_cron, timezone=KST),
                      id="daily", **JOB_OPTS)
    scheduler.add_job(weekly, CronTrigger.from_crontab(settings.schedule_digest_cron, timezone=KST),
                      id="digest", **JOB_OPTS)
    return scheduler
