from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from meeting import job_runs as jr
from meeting.config import Settings

NOW = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)


def test_settings_schedule_defaults():
    s = Settings(database_url="x", _env_file=None)
    assert s.schedule_collect_cron == "0 3 * * *" and s.schedule_digest_cron == "0 16 * * fri"
    assert s.retention_days == 365 and s.ops_slack_channel == ""
    assert s.digest_retry_minutes == 60 and s.digest_max_retries == 3


def test_retention_days_minimum():
    with pytest.raises(ValidationError):
        Settings(database_url="x", retention_days=30, _env_file=None)


def test_start_and_finish_run(session):
    rid = jr.start_run(session, jr.DAILY, NOW)
    row = jr.recent_runs(session)[0]
    assert row.id == rid and row.status == "running" and row.finished_at is None
    jr.finish_run(session, rid, NOW + timedelta(minutes=5), "ok", "요약")
    row = jr.recent_runs(session)[0]
    assert row.status == "ok" and row.summary == "요약"
    assert row.finished_at == (NOW + timedelta(minutes=5)).replace(tzinfo=None)


def test_summary_is_truncated(session):
    rid = jr.start_run(session, jr.DAILY, NOW)
    jr.finish_run(session, rid, NOW, "ok", "가" * 3000)
    assert len(jr.recent_runs(session)[0].summary) == 2000


def _run(session, job, at, status):
    rid = jr.start_run(session, job, at)
    jr.finish_run(session, rid, at, status, "")
    return rid


def test_last_run_filters_by_job_and_status(session):
    yesterday = _run(session, jr.DAILY, NOW - timedelta(days=1), "ok")
    _run(session, jr.DAILY, NOW, "failed")
    _run(session, jr.DIGEST, NOW, "ok")
    assert jr.last_run(session, jr.DAILY, ("ok", "warning")).id == yesterday
    assert jr.last_run(session, jr.DIGEST, ("failed",)) is None


def test_recent_runs_newest_first(session):
    old = _run(session, jr.DAILY, NOW - timedelta(days=2), "ok")
    new = _run(session, jr.DIGEST, NOW, "ok")
    assert [r.id for r in jr.recent_runs(session)] == [new, old]
    assert len(jr.recent_runs(session, limit=1)) == 1


# --- Task 5: 자동 실행 상태 경고 ---
def test_health_warns_when_no_runs(session):
    w = jr.job_health_warnings(session, NOW)
    assert len(w) == 2 and "매일 수집" in w[0] and "주간 자료" in w[1]


def test_health_ok_with_recent_runs(session):
    _run(session, jr.DAILY, NOW - timedelta(days=1), "ok")
    _run(session, jr.DIGEST, NOW - timedelta(days=3), "deferred")
    assert jr.job_health_warnings(session, NOW) == []


def test_health_warns_on_stale_daily(session):
    _run(session, jr.DAILY, NOW - timedelta(hours=27), "ok")
    _run(session, jr.DAILY, NOW - timedelta(hours=3), "failed")
    _run(session, jr.DIGEST, NOW - timedelta(days=1), "ok")
    w = jr.job_health_warnings(session, NOW)
    assert len(w) == 1 and "26시간" in w[0]


def test_health_warns_on_stuck_running(session):
    _run(session, jr.DAILY, NOW - timedelta(hours=1), "ok")
    _run(session, jr.DIGEST, NOW - timedelta(days=1), "ok")
    jr.start_run(session, jr.DIGEST, NOW - timedelta(hours=7))
    w = jr.job_health_warnings(session, NOW)
    assert len(w) == 1 and "끝나지 않은 작업" in w[0] and "digest" in w[0]
