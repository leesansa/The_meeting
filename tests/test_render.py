from dataclasses import replace
from datetime import date, datetime

import pytest

from meeting.digest.render import ChannelActivity, Digest, digest_title, render_markdown, render_notion_blocks
from meeting.digest.summarize import Item, ThreadSummary, Todo
from meeting.digest.topics import Topic
from meeting.messages import KST

S1 = ThreadSummary("1:A", "slack", "dev", [Item("배포를 수요일로 변경", ("m1",))],
                   [Item("수요일 배포", ("m2",))], [Item("롤백 절차 미정", ("m1",))],
                   [Todo("김민수", "배포 공지", ("m2",))])


def make_digest(summaries=(S1,), topics=None, **kw):
    summaries = list(summaries)
    topics = topics if topics is not None else (
        [Topic("배포 일정", "결제 모듈 배포 논의", tuple(s.thread_key for s in summaries))] if summaries else [])
    base = dict(week_start=date(2026, 12, 14),
                period_start_kst=datetime(2026, 12, 14, tzinfo=KST),
                period_end_kst=datetime(2026, 12, 21, tzinfo=KST),
                topics=topics, summaries=summaries,
                activity=[ChannelActivity("slack", "dev", 3, 2)], failed_threads=0, model="m-7b")
    base.update(kw)
    return Digest(**base)


@pytest.fixture
def links():
    return {"m1": "https://acme.slack.com/archives/C1/p1", "m2": "https://acme.slack.com/archives/C1/p2"}


def test_markdown_has_spec_sections_and_links(links):
    md = render_markdown(make_digest(), links)
    assert md.startswith("# 주간 회의 자료 (2026-12-14 ~ 12-20)")
    for h in ["## 1. 주요 논의", "## 2. 결정된 사항", "## 3. 미해결 이슈 / 확인 필요",
              "## 4. 담당자별 할 일", "## 5. 채널별 활동 요약"]:
        assert h in md
    assert "| 담당자 | 할 일 | 출처 |" in md
    assert "[원문](https://acme.slack.com/archives/C1/p2)" in md
    assert "- slack #dev: 메시지 3건, 참여 2명" in md


def test_title_uses_end_date_minus_one_at_midnight():
    assert digest_title(make_digest()) == "주간 회의 자료 (2026-12-14 ~ 12-20)"
    friday = make_digest(period_end_kst=datetime(2026, 12, 18, 16, 0, tzinfo=KST))
    assert digest_title(friday) == "주간 회의 자료 (2026-12-14 ~ 12-18)"


def test_failed_threads_warning(links):
    assert "요약하지 못한 스레드 2건" in render_markdown(make_digest(failed_threads=2), links)


def test_empty_week():
    md = render_markdown(make_digest(summaries=()), {})
    assert "이번 주에는 수집된 논의가 없습니다." in md and "## 5. 채널별 활동 요약" in md
    assert "## 1. 주요 논의" not in md


def test_pipe_in_todo_is_escaped(links):
    s = replace(S1, todos=[Todo("김민수", "a | b", ("m2",))])
    assert "a \\| b" in render_markdown(make_digest(summaries=(s,)), links)


def test_notion_blocks_have_links_and_respect_2000_chars(links):
    s = replace(S1, summary=[Item("가" * 4500, ("m1",))])
    blocks = render_notion_blocks(make_digest(summaries=(s,)), links)
    texts = [rt for b in blocks for rt in b[b["type"]].get("rich_text", [])]
    assert all(len(rt["text"]["content"]) <= 2000 for rt in texts)
    assert any((rt["text"].get("link") or {}).get("url", "").startswith("https://") for rt in texts)
    assert blocks[0]["type"] == "heading_2"
