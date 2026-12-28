"""후보 모델 비교 보고서 (설계 5.4.1 모델 선택). 보고서는 로컬 파일로만 쓴다."""
import time as _time
from datetime import date, datetime

from sqlalchemy.orm import Session

from meeting.digest.runner import week_bounds
from meeting.digest.summarize import ThreadSummary, summarize_thread_with_stats
from meeting.digest.threads import load_threads
from meeting.llm import LLMClient

WARNING = "> 이 보고서에는 사내 대화가 담겨 있습니다. 커밋하거나 외부에 공유하지 마세요."


def _describe(s: ThreadSummary | None) -> list[str]:
    if s is None:
        return ["  - (요약 실패)"]
    out = [f"  - 요약: {i.text}" for i in s.summary]
    out += [f"  - 결정: {i.text}" for i in s.decisions]
    out += [f"  - 미해결: {i.text}" for i in s.open_issues]
    out += [f"  - 할 일: {t.owner} — {t.task}" for t in s.todos]
    return out or ["  - (항목 없음)"]


def evaluate_models(session: Session, clients: list[LLMClient], *, week_start: date | None,
                    now: datetime, max_threads: int, max_chars: int, clock=_time.monotonic) -> str:
    ws, start, end = week_bounds(now, week_start)
    threads = sorted(load_threads(session, start, end), key=lambda t: -len(t.messages))[:max_threads]
    session.rollback()

    stats, outputs = [], {}
    for llm in clients:
        ok = failed = dropped = 0
        elapsed = 0.0
        for t in threads:
            t0 = clock()
            s, d = summarize_thread_with_stats(llm, t, max_chars)
            elapsed += clock() - t0
            dropped += d
            ok, failed = (ok + 1, failed) if s else (ok, failed + 1)
            outputs[(llm.model, t.key)] = s
        avg = elapsed / len(threads) if threads else 0.0
        stats.append(f"| {llm.model} | {ok} | {failed} | {dropped} | {avg:.1f} |")

    lines = [WARNING, "", f"# 모델 비교 ({ws:%Y-%m-%d} 주, 스레드 {len(threads)}개)", "",
             "| 모델 | 성공 스레드 | 요약 실패 | 버린 항목(근거 불일치) | 평균 소요(초) |",
             "|---|---|---|---|---|", *stats, ""]
    for n, t in enumerate(threads, start=1):
        lines.append(f"## 스레드 {n}: #{t.channel_name} (메시지 {len(t.messages)}개)")
        for llm in clients:
            lines.append(f"- **{llm.model}**")
            lines += _describe(outputs[(llm.model, t.key)])
        lines.append("")
    return "\n".join(lines)
