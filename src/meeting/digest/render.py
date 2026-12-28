"""주간 회의 자료를 결정적으로 만든다 (설계 5.4 형식). Markdown과 Notion 블록은 같은 내용이다."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from meeting.digest.summarize import Item, ThreadSummary
from meeting.digest.topics import Topic

NOTION_TEXT_LIMIT = 2000
EMPTY_WEEK = "이번 주에는 수집된 논의가 없습니다."


@dataclass(frozen=True)
class ChannelActivity:
    platform: str
    channel_name: str
    messages: int
    participants: int


@dataclass(frozen=True)
class Digest:
    week_start: date
    period_start_kst: datetime
    period_end_kst: datetime
    topics: list[Topic]
    summaries: list[ThreadSummary]
    activity: list[ChannelActivity]
    failed_threads: int
    model: str


def _end_date(d: Digest) -> date:
    end = d.period_end_kst
    if (end.hour, end.minute, end.second, end.microsecond) == (0, 0, 0, 0):
        end -= timedelta(days=1)
    return end.date()


def digest_title(d: Digest) -> str:
    return f"주간 회의 자료 ({d.week_start:%Y-%m-%d} ~ {_end_date(d):%m-%d})"


# 내부 표현: (kind, payload). bullet/para payload = [(text, url|None), ...]
Part = tuple[str, str | None]


def _source(item_refs: tuple[str, ...], links: dict[str, str]) -> list[Part]:
    url = next((links[r] for r in item_refs if r in links), None)
    return [(" ", None), ("[원문]", url)] if url else []


def _ordered(d: Digest) -> list[ThreadSummary]:
    by_key = {s.thread_key: s for s in d.summaries}
    out = [by_key[k] for t in d.topics for k in t.thread_keys if k in by_key]
    seen = {s.thread_key for s in out}
    return out + [s for s in d.summaries if s.thread_key not in seen]


def _item_bullets(pairs: list[tuple[Item, ThreadSummary]], links) -> list:
    if not pairs:
        return [("bullet", [("없음", None)])]
    return [("bullet", [(f"{i.text} (#{s.channel_name})", None), *_source(i.refs, links)]) for i, s in pairs]


def _sections(d: Digest, links: dict[str, str]) -> list:
    out: list = []
    if d.summaries:
        out.append(("h2", "1. 주요 논의"))
        by_key = {s.thread_key: s for s in d.summaries}
        for t in d.topics:
            out.append(("h3", t.title))
            if t.summary:
                out.append(("para", [(t.summary, None)]))
            for k in t.thread_keys:
                if k in by_key:
                    out += _item_bullets([(i, by_key[k]) for i in by_key[k].summary], links) \
                        if by_key[k].summary else []
        ordered = _ordered(d)
        out.append(("h2", "2. 결정된 사항"))
        out += _item_bullets([(i, s) for s in ordered for i in s.decisions], links)
        out.append(("h2", "3. 미해결 이슈 / 확인 필요"))
        out += _item_bullets([(i, s) for s in ordered for i in s.open_issues], links)
        out.append(("h2", "4. 담당자별 할 일"))
        todos = sorted(((t, s) for s in ordered for t in s.todos), key=lambda p: p[0].owner)
        out.append(("todos", todos))
    elif d.failed_threads:
        out.append(("para", [("모든 스레드의 요약에 실패했습니다.", None)]))
    else:
        out.append(("para", [(EMPTY_WEEK, None)]))
    out.append(("h2", "5. 채널별 활동 요약"))
    acts = sorted(d.activity, key=lambda a: -a.messages)
    out += [("bullet", [(f"{a.platform} #{a.channel_name}: 메시지 {a.messages}건, 참여 {a.participants}명", None)])
            for a in acts] or [("bullet", [("없음", None)])]
    out.append(("divider", None))
    if d.failed_threads:
        out.append(("quote", f"⚠️ 요약하지 못한 스레드 {d.failed_threads}건이 있습니다. 조회 화면에서 원문을 확인하세요."))
    out.append(("para", [(f"모델: {d.model} · 대상 기간: {d.period_start_kst:%Y-%m-%d %H:%M} ~ "
                          f"{d.period_end_kst:%Y-%m-%d %H:%M} KST", None)]))
    return out


def _md_parts(parts: list[Part]) -> str:
    return "".join(f"[{t.strip('[]')}]({u})" if u else t for t, u in parts)


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render_markdown(d: Digest, links: dict[str, str]) -> str:
    lines = [f"# {digest_title(d)}"]
    for kind, payload in _sections(d, links):
        if kind == "h2":
            lines += ["", f"## {payload}"]
        elif kind == "h3":
            lines += ["", f"### {payload}"]
        elif kind == "para":
            lines.append("")
            lines.append(_md_parts(payload))
        elif kind == "bullet":
            lines.append(f"- {_md_parts(payload)}")
        elif kind == "todos":
            if not payload:
                lines.append("- 없음")
            else:
                lines += ["| 담당자 | 할 일 | 출처 |", "|---|---|---|"]
                for t, _s in payload:
                    src = _md_parts(_source(t.refs, links)).strip()
                    lines.append(f"| {_cell(t.owner)} | {_cell(t.task)} | {src} |")
        elif kind == "divider":
            lines += ["", "---"]
        elif kind == "quote":
            lines += ["", f"> {payload}"]
    return "\n".join(lines).strip() + "\n"


def _rich(parts: list[Part]) -> list[dict]:
    out = []
    for text, url in parts:
        for i in range(0, max(len(text), 1), NOTION_TEXT_LIMIT):
            piece = {"type": "text", "text": {"content": text[i:i + NOTION_TEXT_LIMIT]}}
            if url:
                piece["text"]["link"] = {"url": url}
            out.append(piece)
    return out


def _block(kind: str, parts: list[Part]) -> dict:
    return {"object": "block", "type": kind, kind: {"rich_text": _rich(parts)}}


def render_notion_blocks(d: Digest, links: dict[str, str]) -> list[dict]:
    blocks = []
    for kind, payload in _sections(d, links):
        if kind == "h2":
            blocks.append(_block("heading_2", [(payload, None)]))
        elif kind == "h3":
            blocks.append(_block("heading_3", [(payload, None)]))
        elif kind == "para":
            blocks.append(_block("paragraph", payload))
        elif kind == "bullet":
            blocks.append(_block("bulleted_list_item", payload))
        elif kind == "todos":
            items = [[(f"{t.owner}: {t.task}", None), *_source(t.refs, links)] for t, _ in payload]
            blocks += [_block("bulleted_list_item", p) for p in items] or \
                [_block("bulleted_list_item", [("없음", None)])]
        elif kind == "divider":
            blocks.append({"object": "block", "type": "divider", "divider": {}})
        elif kind == "quote":
            blocks.append(_block("quote", [(payload, None)]))
    return blocks
