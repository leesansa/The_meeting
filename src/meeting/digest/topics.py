"""스레드 요약을 비슷한 주제끼리 묶는다 (설계 5.4.1 2단계)."""
import json
from dataclasses import dataclass

from meeting.digest.summarize import ThreadSummary, parse_json_object
from meeting.llm import LLMClient

TOPIC_SYSTEM_PROMPT = """당신은 사내 주간 회의 자료 작성을 돕는 보조입니다.
아래에 이번 주 대화 스레드들의 요약이 T번호와 함께 주어집니다.
비슷한 논의끼리 묶어 주제를 만드세요.

규칙:
- 입력에 없는 내용은 쓰지 마세요.
- 주제 제목은 20자 안팎, 주제 요약은 한두 문장으로 쓰세요.
- 출력은 아래 형식의 JSON 객체 하나뿐이어야 합니다.

형식:
{"topics": [{"title": "주제 제목", "summary": "주제 요약", "threads": ["T1", "T3"]}]}"""

RETRY_SUFFIX = "\n\n반드시 위 형식의 JSON 객체 하나만 출력하세요."


@dataclass(frozen=True)
class Topic:
    title: str
    summary: str
    thread_keys: tuple[str, ...]


def _own_topic(s: ThreadSummary) -> Topic:
    first = s.summary[0].text if s.summary else "요약 없음"
    return Topic(f"#{s.channel_name} {first[:20]}", first, (s.thread_key,))


def _line(n: int, s: ThreadSummary) -> str:
    texts = " / ".join(i.text for i in s.summary) or "(요약 없음)"
    return f"T{n}: [#{s.channel_name}] {texts}"


def _batches(lines: list[str], max_chars: int) -> list[list[str]]:
    out: list[list[str]] = [[]]
    size = 0
    for line in lines:
        if out[-1] and size + len(line) + 1 > max_chars:
            out.append([])
            size = 0
        out[-1].append(line)
        size += len(line) + 1
    return out


def _ask(llm: LLMClient, user: str) -> list | None:
    for prompt in (user, user + RETRY_SUFFIX):
        try:
            topics = parse_json_object(llm.complete(TOPIC_SYSTEM_PROMPT, prompt)).get("topics")
        except (ValueError, json.JSONDecodeError):
            continue
        if isinstance(topics, list):
            return topics
    return None


def group_topics(llm: LLMClient, summaries: list[ThreadSummary], max_chars: int = 6000) -> list[Topic]:
    if len(summaries) <= 1:
        return [_own_topic(s) for s in summaries]
    by_label = {f"T{n}": s for n, s in enumerate(summaries, start=1)}
    lines = [_line(n, s) for n, s in enumerate(summaries, start=1)]

    topics: list[Topic] = []
    assigned: set[str] = set()
    for batch in _batches(lines, max_chars):
        raw_topics = _ask(llm, "\n".join(batch))
        if raw_topics is None:
            continue
        for raw in raw_topics:
            if not isinstance(raw, dict):
                continue
            keys = []
            for label in raw.get("threads") or []:
                s = by_label.get(str(label).strip())
                if s and s.thread_key not in assigned:
                    assigned.add(s.thread_key)
                    keys.append(s.thread_key)
            title = str(raw.get("title") or "").strip()
            if keys and title:
                topics.append(Topic(title, str(raw.get("summary") or "").strip(), tuple(keys)))
    topics += [_own_topic(s) for s in summaries if s.thread_key not in assigned]
    return topics
