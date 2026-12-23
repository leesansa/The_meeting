"""스레드별 요약 (설계 5.4.1 1단계). 근거 메시지 ID가 맞지 않는 항목은 버린다."""
import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from meeting.digest.threads import Thread, chunk_thread, thread_text
from meeting.llm import LLMClient, LLMRequestError

SUMMARY_SYSTEM_PROMPT = """당신은 사내 주간 회의 자료 작성을 돕는 보조입니다.
아래에 한 채널의 대화 스레드가 주어집니다. 각 줄은 [메시지ID] 작성자 (시각): 본문 형식입니다.

규칙:
- 주어진 메시지에 없는 내용은 절대 지어내지 마세요.
- 출력은 아래 형식의 JSON 객체 하나뿐이어야 합니다. 설명 문장을 붙이지 마세요.
- 모든 항목의 refs에는 근거가 된 메시지ID(m숫자)를 1개 이상 넣으세요.
- 결정된 사항, 미해결 이슈, 할 일이 없으면 빈 배열로 두세요.
- 할 일의 담당자(owner)는 메시지에 나온 이름 그대로 쓰고, 알 수 없으면 "미정"으로 쓰세요.
- 한국어로 간결하게 쓰세요.

형식:
{"summary": {"text": "스레드 요약 한두 문장", "refs": ["m1"]},
 "decisions": [{"text": "결정된 내용", "refs": ["m2"]}],
 "open_issues": [{"text": "미해결 이슈", "refs": ["m3"]}],
 "todos": [{"owner": "담당자", "task": "할 일", "refs": ["m4"]}]}"""

RETRY_SUFFIX = "\n\n반드시 위 형식의 JSON 객체 하나만 출력하세요."
REQUIRED_KEYS = {"summary", "decisions", "open_issues", "todos"}
_REF = re.compile(r"^\[?m?(\d+)\]?$")


@dataclass(frozen=True)
class Item:
    text: str
    refs: tuple[str, ...]


@dataclass(frozen=True)
class Todo:
    owner: str
    task: str
    refs: tuple[str, ...]


@dataclass(frozen=True)
class ThreadSummary:
    thread_key: str
    platform: str
    channel_name: str
    summary: list[Item]
    decisions: list[Item]
    open_issues: list[Item]
    todos: list[Todo]


def parse_json_object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("JSON 객체가 없습니다")
    value = json.loads(text[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError("JSON 객체가 아닙니다")
    return value


def ask_json(llm: LLMClient, system: str, user: str, accept: Callable[[dict], bool]) -> dict | None:
    """JSON 객체로 답을 받는다. 형식이 틀리면 한 번 더 묻고, 그래도 틀리면 None."""
    for prompt in (user, user + RETRY_SUFFIX):
        try:
            data = parse_json_object(llm.complete(system, prompt))
        except LLMRequestError:
            return None  # 이 요청만 거절됨(예: 입력 한도 초과). 다시 보내도 같다.
        except ValueError:  # JSONDecodeError 포함
            continue
        if accept(data):
            return data
    return None


def _norm_refs(raw) -> tuple[str, ...] | None:
    if not isinstance(raw, list) or not raw:
        return None
    out = []
    for r in raw:
        m = _REF.match(str(r).strip())
        if not m:
            return None
        out.append(f"m{m.group(1)}")
    return tuple(out)


class _Validator:
    def __init__(self, allowed: set[str]):
        self.allowed = allowed
        self.dropped = 0

    def refs(self, raw) -> tuple[str, ...] | None:
        refs = _norm_refs(raw)
        if refs is None or not set(refs) <= self.allowed:
            return None
        return refs

    def item(self, raw) -> Item | None:
        if isinstance(raw, dict):
            text = str(raw.get("text") or "").strip()
            refs = self.refs(raw.get("refs"))
            if text and refs:
                return Item(text, refs)
        self.dropped += 1
        return None

    def todo(self, raw) -> Todo | None:
        if isinstance(raw, dict):
            task = str(raw.get("task") or "").strip()
            owner = str(raw.get("owner") or "").strip() or "미정"
            refs = self.refs(raw.get("refs"))
            if task and refs:
                return Todo(owner, task, refs)
        self.dropped += 1
        return None


def list_field(data: dict, key: str) -> list:
    value = data.get(key)
    return value if isinstance(value, list) else []


def summarize_thread_with_stats(llm: LLMClient, thread: Thread,
                                max_chars: int) -> tuple[ThreadSummary | None, int]:
    summary, decisions, issues, todos = [], [], [], []
    dropped = 0
    for chunk in chunk_thread(thread, max_chars):
        user = f"채널: #{chunk.channel_name} ({chunk.platform})\n\n{thread_text(chunk)}"
        data = ask_json(llm, SUMMARY_SYSTEM_PROMPT, user, lambda d: REQUIRED_KEYS <= d.keys())
        if data is None:
            return None, dropped  # 일부만 요약하면 빠진 내용을 알 수 없으므로 스레드 전체를 실패로 센다.
        v = _Validator({m.ref for m in chunk.messages})
        summary += filter(None, [v.item(data.get("summary"))])
        decisions += filter(None, map(v.item, list_field(data, "decisions")))
        issues += filter(None, map(v.item, list_field(data, "open_issues")))
        todos += filter(None, map(v.todo, list_field(data, "todos")))
        dropped += v.dropped
    if not (summary or decisions or issues or todos):
        return None, dropped  # 근거가 맞는 항목이 하나도 없으면 실패로 센다.
    return ThreadSummary(thread.key, thread.platform, thread.channel_name,
                         summary, decisions, issues, todos), dropped


def summarize_thread(llm: LLMClient, thread: Thread, max_chars: int) -> ThreadSummary | None:
    return summarize_thread_with_stats(llm, thread, max_chars)[0]
