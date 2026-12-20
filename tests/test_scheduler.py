from datetime import UTC, date, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from meeting.config import Settings
from meeting.jobs import JobOutcome
from meeting.scheduler import build_scheduler

BASE = dict(database_url="x", _env_file=None)
T0 = datetime(2026, 12, 20, 0, 0, tzinfo=UTC)  # 일요일 09:00 KST


def _build(settings=None, run_digest=None, now=T0):
    sched = BackgroundScheduler(timezone="UTC")  # 서버가 UTC여도 한국 시간으로 돌아야 한다
    build_scheduler(settings or Settings(**BASE), run_daily=lambda: None,
                    run_digest=run_digest or (lambda week, attempt, as_of: JobOutcome("ok", "")),
                    scheduler=sched, now_fn=lambda: now)
    return sched


def _job(sched, job_id):
    return next(j for j in sched.get_jobs() if j.id == job_id)


def test_jobs_registered_in_korea_time():
    nxt = _job(_build(), "daily").trigger.get_next_fire_time(None, T0)
    assert nxt == datetime(2026, 12, 20, 18, 0, tzinfo=UTC)


def test_digest_trigger_is_friday_16_kst():
    nxt = _job(_build(), "digest").trigger.get_next_fire_time(None, T0)
    assert nxt == datetime(2026, 12, 25, 7, 0, tzinfo=UTC)


def test_job_options_prevent_overlap():
    sched = _build()
    for job_id in ("daily", "digest"):
        j = _job(sched, job_id)
        assert j.max_instances == 1 and j.coalesce is True and j.misfire_grace_time == 3600


def test_custom_cron_from_settings():
    sched = _build(Settings(**BASE, schedule_collect_cron="30 2 * * *"))
    nxt = _job(sched, "daily").trigger.get_next_fire_time(None, T0)
    assert nxt == datetime(2026, 12, 20, 17, 30, tzinfo=UTC)


def test_deferred_digest_schedules_retry_for_same_week():
    calls = []

    def run_digest(week, attempt, as_of):
        calls.append((week, attempt))
        return JobOutcome("deferred", "")

    fri = datetime(2026, 12, 25, 7, 0, tzinfo=UTC)
    sched = _build(run_digest=run_digest, now=fri)
    _job(sched, "digest").func()
    assert calls == [(date(2026, 12, 21), 1)]
    retry = _job(sched, "digest-retry")
    assert retry.args == (date(2026, 12, 21), 2, fri)
    assert retry.trigger.run_date == fri + timedelta(minutes=60)


def test_successful_digest_schedules_no_retry():
    sched = _build()
    _job(sched, "digest").func()
    assert [j.id for j in sched.get_jobs() if j.id == "digest-retry"] == []


def test_retry_keeps_first_attempt_time():
    clock = {"now": datetime(2026, 12, 25, 7, 0, tzinfo=UTC)}  # 금요일 16:00 KST
    calls = []

    def run_digest(week, attempt, as_of):
        calls.append((week, attempt, as_of))
        return JobOutcome("deferred", "")

    sched = BackgroundScheduler(timezone="UTC")
    build_scheduler(Settings(**BASE), run_daily=lambda: None, run_digest=run_digest,
                    scheduler=sched, now_fn=lambda: clock["now"])
    first = clock["now"]
    _job(sched, "digest").func()
    retry = _job(sched, "digest-retry")
    assert retry.args == (date(2026, 12, 21), 2, first)
    clock["now"] = datetime(2026, 12, 26, 3, 0, tzinfo=UTC)  # 토요일 재시도
    sched.remove_job("digest-retry")
    retry.func(*retry.args)
    assert calls[-1] == (date(2026, 12, 21), 2, first)
    assert _job(sched, "digest-retry").args == (date(2026, 12, 21), 3, first)
