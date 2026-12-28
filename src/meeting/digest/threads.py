"""한 주의 메시지를 스레드 단위 '논의 덩어리'로 묶고, 모델 입력 한도에 맞게 나눈다."""
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import tuple_
from sqlalchemy.orm import Session

from meeting.db.tables import channels, messages
from meeting.messages import AUTHOR_NAME, select_live_messages, to_kst, to_utc_naive

TRUNCATED = " …(생략)"


@dataclass(frozen=True)
class ThreadMessage:
    ref: str
    author: str
    at_kst: datetime
    body: str
    permalink: str


@dataclass(frozen=True)
class Thread:
    key: str
    platform: str
    channel_name: str
    messages: list[ThreadMessage]


def _base_query():
    return select_live_messages(
        messages.c.id, messages.c.kind, messages.c.channel_id, messages.c.thread_key, messages.c.created_at,
        messages.c.body, messages.c.permalink, messages.c.platform, channels.c.name,
        AUTHOR_NAME.label("author"))


def load_threads(session: Session, start_utc: datetime, end_utc: datetime) -> list[Thread]:
    rows = list(session.execute(_base_query().where(
        messages.c.created_at >= to_utc_naive(start_utc),
        messages.c.created_at < to_utc_naive(end_utc),
    )))
    keys = {(r.channel_id, r.thread_key) for r in rows if r.kind == "reply" and r.thread_key}
    keys -= {(r.channel_id, r.thread_key) for r in rows if r.kind == "message"}
    if keys:
        # 기간 밖에 있는 부모 메시지를 맥락으로 함께 넣는다
        parent_cond = tuple_(messages.c.channel_id, messages.c.thread_key).in_(keys)
        parents = session.execute(_base_query().where(messages.c.kind == "message", parent_cond))
        rows.extend(parents)

    groups: dict[str, list] = {}
    for r in rows:
        key = f"{r.channel_id}:{r.thread_key}" if r.thread_key else f"{r.channel_id}:m{r.id}"
        groups.setdefault(key, []).append(r)

    threads = []
    for key, rs in groups.items():
        rs.sort(key=lambda r: (r.created_at, r.id))
        threads.append(Thread(
            key=key, platform=rs[0].platform, channel_name=rs[0].name,
            messages=[ThreadMessage(f"m{r.id}", r.author, to_kst(r.created_at),
                                    r.body, r.permalink) for r in rs],
        ))
    threads.sort(key=lambda t: t.messages[0].at_kst)
    return threads


MAX_AUTHOR = 40


def _line(m: ThreadMessage) -> str:
    body = " ".join(m.body.split("\n"))
    author = m.author if len(m.author) <= MAX_AUTHOR else m.author[:MAX_AUTHOR] + "…"
    return f"[{m.ref}] {author} ({m.at_kst:%m-%d %H:%M}): {body}"


def thread_text(thread: Thread) -> str:
    return "\n".join(_line(m) for m in thread.messages)


def _fit(m: ThreadMessage, max_chars: int) -> ThreadMessage:
    if len(_line(m)) <= max_chars:
        return m
    overhead = len(_line(replace(m, body=""))) + len(TRUNCATED)
    return replace(m, body=m.body[:max(0, min(max_chars - 100, max_chars - overhead))] + TRUNCATED)


def chunk_thread(thread: Thread, max_chars: int) -> list[Thread]:
    if len(thread_text(thread)) <= max_chars:
        return [thread]
    chunks: list[list[ThreadMessage]] = [[]]
    size = 0
    for m in (_fit(m, max_chars) for m in thread.messages):
        n = len(_line(m)) + (1 if chunks[-1] else 0)
        if chunks[-1] and size + n > max_chars:
            chunks.append([])
            n = len(_line(m))
            size = 0
        chunks[-1].append(m)
        size += n
    return [replace(thread, messages=c) for c in chunks]
