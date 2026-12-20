import json

import pytest

from meeting.digest.summarize import Item, ThreadSummary
from meeting.digest.topics import group_topics
from tests.fakes import FakeLLM


def ts(key, text, channel="dev"):
    return ThreadSummary(key, "slack", channel, [Item(text, ("m1",))], [], [], [])


@pytest.fixture
def one_summary():
    return ts("1:A", "배포 일정 논의")


@pytest.fixture
def three_summaries():
    return [ts("1:A", "배포 일정 논의"), ts("1:B", "배포 롤백 절차"), ts("2:C", "디자인 시안 검토", "design")]


def test_single_summary_needs_no_llm_call(one_summary):
    llm = FakeLLM([])
    assert [t.thread_keys for t in group_topics(llm, [one_summary])] == [("1:A",)]
    assert llm.calls == []


def test_unassigned_and_unknown_threads_are_handled(three_summaries):
    llm = FakeLLM([json.dumps({"topics": [{"title": "배포", "summary": "배포 논의",
                                           "threads": ["T1", "T9", "T1"]}]}, ensure_ascii=False)])
    topics = group_topics(llm, three_summaries)
    assert topics[0].thread_keys == ("1:A",)
    assert sorted(k for t in topics for k in t.thread_keys) == ["1:A", "1:B", "2:C"]
    assert topics[1].title.startswith("#dev")


def test_topic_failure_falls_back_to_one_topic_per_thread(three_summaries):
    topics = group_topics(FakeLLM(["모르겠어요", "여전히 아님"]), three_summaries)
    assert len(topics) == 3
