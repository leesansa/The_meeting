"""자동 실행 기록 (job_runs). 관리 화면과 "2주 연속 자동 실행" 확인에 쓴다."""
from datetime import datetime, timedelta

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from meeting.db.tables import job_runs
from meeting.messages import to_kst, to_utc_naive

DAILY = "daily"
DIGEST = "digest"
SUMMARY_MAX = 2000


def start_run(session: Session, job: str, now: datetime) -> int:
    r = session.execute(insert(job_runs).values(job=job, started_at=to_utc_naive(now), status="running"))
    session.commit()
    return r.inserted_primary_key[0]


def finish_run(session: Session, run_id: int, now: datetime, status: str, summary: str) -> None:
    session.execute(update(job_runs).where(job_runs.c.id == run_id).values(
        finished_at=to_utc_naive(now), status=status, summary=summary[:SUMMARY_MAX]))
    session.commit()


def recent_runs(session: Session, limit: int = 20):
    return session.execute(
        select(job_runs).order_by(job_runs.c.started_at.desc(), job_runs.c.id.desc()).limit(limit)).all()


def last_run(session: Session, job: str, statuses: tuple[str, ...]):
    return session.execute(
        select(job_runs).where(job_runs.c.job == job, job_runs.c.status.in_(statuses))
        .order_by(job_runs.c.started_at.desc(), job_runs.c.id.desc()).limit(1)).first()


def abandon_running(session: Session, now: datetime) -> int:
    """스케줄러가 다시 시작될 때, 이전 프로세스가 끝내지 못한 실행을 실패로 닫는다."""
    n = session.execute(update(job_runs).where(job_runs.c.status == "running").values(
        status="failed", finished_at=to_utc_naive(now),
        summary="중단됨: 실행 중에 스케줄러가 멈췄거나 다시 시작됐습니다")).rowcount
    session.commit()
    return n


DAILY_STALE = timedelta(hours=26)
DIGEST_STALE = timedelta(days=8)
STUCK = timedelta(hours=6)


def job_health_warnings(session: Session, now: datetime, *, digest_enabled: bool = True) -> list[str]:
    """스케줄러가 멈췄거나 작업이 끝나지 않은 것을 관리 화면에서 알아채기 위한 경고.
    주간 자료를 꺼 두었으면(digest_enabled=False) 그 작업은 확인하지 않는다."""
    out = []
    cut = to_utc_naive(now)
    daily = last_run(session, DAILY, ("ok", "warning"))
    if daily is None or daily.started_at < cut - DAILY_STALE:
        out.append("매일 수집이 26시간 넘게 성공하지 않았습니다. 스케줄러 컨테이너를 확인하세요.")
    digest = last_run(session, DIGEST, ("running", "ok", "warning", "deferred", "failed"))
    if digest_enabled and (digest is None or digest.started_at < cut - DIGEST_STALE):
        out.append("주간 자료 작업이 8일 넘게 실행되지 않았습니다.")
    stuck = session.execute(select(job_runs).where(
        job_runs.c.status == "running", job_runs.c.started_at < cut - STUCK)
        .order_by(job_runs.c.started_at)).all()
    for r in stuck:
        at = f"{to_kst(r.started_at):%Y-%m-%d %H:%M}"
        out.append(f"끝나지 않은 작업이 있습니다: {r.job} ({at} 시작)")
    return out
