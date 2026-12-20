"""5단계 최종 검토에서 나온 문제."""
from datetime import UTC, date, datetime, timedelta

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from pydantic import ValidationError
from sqlalchemy import text

from meeting import job_runs as jr
from meeting.config import Settings
from meeting.jobs import JobOutcome
from meeting.scheduler import build_scheduler

BASE = dict(database_url="x", _env_file=None)
NOW = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)


def test_db_errors_do_not_contain_parameter_values(sessions):
    with pytest.raises(Exception) as err:
        with sessions() as s:
            s.execute(text("SELECT * FROM no_such_table WHERE body = :b"), {"b": "비밀 본문"})
    assert "비밀 본문" not in str(err.value)


def _sched(run_digest, alerts, run_daily=lambda: None, settings=None):
    sched = BackgroundScheduler(timezone="UTC")
    build_scheduler(settings or Settings(**BASE, digest_max_retries=3), run_daily=run_daily,
                    run_digest=run_digest, scheduler=sched, now_fn=lambda: NOW, alert=alerts.append)
    return sched


def _job(sched, job_id):
    return next((j for j in sched.get_jobs() if j.id == job_id), None)


def test_digest_exception_alerts_and_schedules_retry():
    alerts = []

    def boom(week, attempt, as_of):
        raise ValueError("MEETING_LLM_BASE_URL 오류")

    sched = _sched(boom, alerts)
    _job(sched, "digest").func()
    assert len(alerts) == 1 and "MEETING_LLM_BASE_URL 오류" in alerts[0]
    assert _job(sched, "digest-retry").args[1] == 2


def test_digest_exception_on_last_retry_alerts_failed():
    alerts = []

    def boom(week, attempt, as_of):
        raise ValueError("DB down")

    sched = _sched(boom, alerts)
    _job(sched, "digest").func()  # 예약된 재시도 함수를 마지막 시도 번호로 직접 부른다
    retry = _job(sched, "digest-retry")
    sched.remove_job("digest-retry")
    retry.func(date(2026, 12, 14), 4, retry.args[2])
    assert "실패" in alerts[-1] and _job(sched, "digest-retry") is None


def test_daily_exception_alerts():
    alerts = []

    def boom():
        raise RuntimeError("DB connection refused")

    sched = _sched(lambda w, a, t: JobOutcome("ok", ""), alerts, run_daily=boom)
    _job(sched, "daily").func()
    assert len(alerts) == 1 and "DB connection refused" in alerts[0]


def test_abandon_running_marks_old_runs_failed(session):
    rid = jr.start_run(session, jr.DAILY, NOW - timedelta(hours=1))
    assert jr.abandon_running(session, NOW) == 1
    row = jr.recent_runs(session)[0]
    assert row.id == rid and row.status == "failed" and "중단" in row.summary
    assert jr.job_health_warnings(session, NOW + timedelta(minutes=1))[-1].startswith("끝나지 않은") is False


def test_numeric_weekday_in_cron_is_rejected():
    with pytest.raises(ValidationError, match="mon"):
        Settings(**BASE, schedule_digest_cron="0 16 * * 5")
    with pytest.raises(ValidationError):
        Settings(**BASE, schedule_collect_cron="not a cron")
    assert Settings(**BASE, schedule_digest_cron="0 8 * * mon-fri").schedule_digest_cron == "0 8 * * mon-fri"
