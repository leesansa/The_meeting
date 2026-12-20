"""자동 실행 기록 (job_runs). 관리 화면과 "2주 연속 자동 실행" 확인에 쓴다."""
from datetime import datetime

from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session

from meeting.db.tables import job_runs
from meeting.messages import to_utc_naive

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
