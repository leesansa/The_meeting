"""백업이 끊겼는지 확인한다. 백업 파일은 deploy/oracle/backup.sh가 만들고, 여기서는 내용을 읽지 않는다."""
from datetime import UTC, datetime
from pathlib import Path


def backup_problem(directory: str, now: datetime, max_age_hours: int = 24) -> str | None:
    times = [f.stat().st_mtime for f in Path(directory).glob("meeting-*.sql.gz")]
    if not times:
        return "DB 백업 파일이 없습니다"
    latest = datetime.fromtimestamp(max(times), UTC)
    if (now - latest).total_seconds() > max_age_hours * 3600:
        return f"DB 백업이 {max_age_hours}시간 넘게 만들어지지 않았습니다 (마지막: {latest:%Y-%m-%d %H:%M} UTC)"
    return None
