"""스케줄러 (설계 5.6): 한국 시간 cron으로 매일 작업과 주간 작업을 돌린다.

컨테이너 시간대와 상관없이 Asia/Seoul 기준이다. 스케줄러는 1개만 띄운다.
"""
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from apscheduler.schedulers.base import BaseScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from meeting.digest.runner import week_of
from meeting.jobs import PREFIX, JobOutcome
from meeting.messages import KST

JOB_OPTS = dict(max_instances=1, coalesce=True, misfire_grace_time=3600, replace_existing=True)


def schedule_retry(scheduler: BaseScheduler, settings, func: Callable, *, week_start: date,
                   attempt: int, now: datetime, as_of: datetime) -> None:
    scheduler.add_job(func, DateTrigger(run_date=now + timedelta(minutes=settings.digest_retry_minutes)),
                      args=(week_start, attempt, as_of), id="digest-retry", **JOB_OPTS)


def build_scheduler(settings, *, run_daily: Callable[[], object],
                    run_digest: Callable[[date, int, datetime], JobOutcome],
                    scheduler: BaseScheduler | None = None,
                    now_fn: Callable[[], datetime] = lambda: datetime.now(UTC),
                    alert: Callable[[str], object] = print) -> BaseScheduler:
    """alert: 작업 밖에서 난 예외(설정 오류, DB 접속 실패 등)를 운영 채널로 알리는 함수."""
    if scheduler is None:
        from apscheduler.schedulers.blocking import BlockingScheduler
        scheduler = BlockingScheduler(timezone=KST)

    def digest_attempt(week_start: date, attempt: int, as_of: datetime) -> None:
        # as_of: 첫 시도 시각. 재시도해도 자료 기간은 이 시각까지다.
        try:
            outcome = run_digest(week_start, attempt, as_of)
        except Exception as e:  # 예외로 재시도 사슬이 조용히 끊기지 않게 한다
            limit = settings.digest_max_retries
            if attempt <= limit:
                alert(f"{PREFIX} 주간 자료({week_start} 주) 작업 오류: {type(e).__name__}: {e} "
                      f"— {settings.digest_retry_minutes}분 뒤 다시 시도합니다 ({attempt}/{limit}).")
                schedule_retry(scheduler, settings, digest_attempt, week_start=week_start,
                               attempt=attempt + 1, now=now_fn(), as_of=as_of)
            else:
                alert(f"{PREFIX} 주간 자료({week_start} 주) 생성 실패: {type(e).__name__}: {e} "
                      f"(재시도 {limit}회 모두 실패). digest 명령으로 직접 실행하세요.")
            return
        if outcome.status == "deferred":
            # 재시도는 처음 실행한 주와 시각을 그대로 쓴다 (토요일에 재시도해도 금요일까지의 자료).
            schedule_retry(scheduler, settings, digest_attempt, week_start=week_start,
                           attempt=attempt + 1, now=now_fn(), as_of=as_of)

    def weekly() -> None:
        now = now_fn()
        digest_attempt(week_of(now), 1, now)

    def daily() -> None:
        try:
            run_daily()
        except Exception as e:
            alert(f"{PREFIX} 매일 작업 오류: {type(e).__name__}: {e}")

    scheduler.add_job(daily, CronTrigger.from_crontab(settings.schedule_collect_cron, timezone=KST),
                      id="daily", **JOB_OPTS)
    if settings.schedule_digest_cron:  # 비우면 주간 자료를 만들지 않는다
        scheduler.add_job(weekly, CronTrigger.from_crontab(settings.schedule_digest_cron, timezone=KST),
                          id="digest", **JOB_OPTS)
    return scheduler
