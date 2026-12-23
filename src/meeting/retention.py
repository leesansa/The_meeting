"""보관 기간 정리 (설계 6장): 기간이 지난 원본 메시지를 매일 지운다.

주간 자료(digests)와 조회 기록(access_log)은 지우지 않는다.
"""
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from meeting.messages import to_utc_naive


def purge_expired_messages(sessions: sessionmaker, *, now: datetime, days: int, batch: int = 1000) -> int:
    cutoff = to_utc_naive(now - timedelta(days=days))
    total = 0
    while True:
        # 한 번에 많이 지우면 잠금이 길어지므로 batch 건씩 나눠 커밋한다.
        with sessions.begin() as s:
            n = s.execute(text("DELETE FROM messages WHERE created_at < :cutoff ORDER BY created_at LIMIT :n"),
                          {"cutoff": cutoff, "n": batch}).rowcount
        total += n
        if n < batch:
            return total
