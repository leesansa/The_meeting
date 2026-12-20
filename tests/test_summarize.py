import json
from datetime import datetime

import pytest

from meeting.digest.summarize import summarize_thread, summarize_thread_with_stats
from meeting.digest.threads import Thread, ThreadMessage
from meeting.llm import LLMUnavailable
from meeting.messages import KST
from tests.fakes import FakeLLM

AT = datetime(2026, 12, 18, 14, 2, tzinfo=KST)
GOOD = json.dumps({"summary": {"text": "배포를 수요일로 변경", "refs": ["m1", "m2"]},
                   "decisions": [{"text": "수요일 배포", "refs": ["m2"]}],
                   "open_issues": [],
                   "todos": [{"owner": "김민수", "task": "배포 공지", "refs": ["m2"]}]},
                  ensure_ascii=False)


@pytest.fixture
def thread_m1_m2():
    return Thread("1:T", "slack", "dev", [ThreadMessage("m1", "김민수", AT, "배포 언제?", "u1"),
                                          ThreadMessage("m2", "이지은", AT, "수요일로", "u2")])


@pytest.fixture
def long_thread():
    return Thread("1:L", "slack", "dev",
                  [ThreadMessage(f"m{i}", "김", AT, "가" * 30, f"u{i}") for i in range(50)])


def test_valid_summary_is_parsed(thread_m1_m2):
    s = summarize_thread(FakeLLM([GOOD]), thread_m1_m2, 6000)
    assert s.summary[0].text == "배포를 수요일로 변경"
    assert s.decisions[0].refs == ("m2",) and s.todos[0].owner == "김민수"
    assert s.channel_name == "dev" and s.thread_key == "1:T"


def test_items_with_unknown_or_missing_refs_are_dropped(thread_m1_m2):
    bad = json.dumps({"summary": {"text": "요약", "refs": ["m1"]},
                      "decisions": [{"text": "지어낸 결정", "refs": ["m999"]},
                                    {"text": "근거 없음", "refs": []},
                                    {"text": "정상 결정", "refs": ["[m2]"]}],
                      "open_issues": [], "todos": []}, ensure_ascii=False)
    s, dropped = summarize_thread_with_stats(FakeLLM([bad]), thread_m1_m2, 6000)
    assert [d.text for d in s.decisions] == ["정상 결정"] and dropped == 2


def test_prose_wrapped_json_and_code_fence_are_accepted(thread_m1_m2):
    s = summarize_thread(FakeLLM([f"다음은 요약입니다.\n```json\n{GOOD}\n```"]), thread_m1_m2, 6000)
    assert s is not None


def test_invalid_json_is_retried_once_then_succeeds(thread_m1_m2):
    llm = FakeLLM(["요약할 수 없습니다", GOOD])
    assert summarize_thread(llm, thread_m1_m2, 6000) is not None
    assert len(llm.calls) == 2 and "JSON 객체 하나만" in llm.calls[1][1]


def test_invalid_json_twice_returns_none(thread_m1_m2):
    llm = FakeLLM(["아니요", "{깨진"])
    assert summarize_thread(llm, thread_m1_m2, 6000) is None
    assert len(llm.calls) == 2


def test_long_thread_summarized_per_chunk_and_merged(long_thread):
    r1 = json.dumps({"summary": {"text": "앞부분", "refs": ["m0"]}, "decisions": [],
                     "open_issues": [], "todos": []}, ensure_ascii=False)
    r2 = json.dumps({"summary": {"text": "뒷부분", "refs": ["m49"]}, "decisions": [],
                     "open_issues": [], "todos": []}, ensure_ascii=False)
    s = summarize_thread(FakeLLM([r1, r2]), long_thread, 1500)
    assert [i.text for i in s.summary] == ["앞부분", "뒷부분"]


def test_llm_unavailable_propagates(thread_m1_m2):
    with pytest.raises(LLMUnavailable):
        summarize_thread(FakeLLM([LLMUnavailable("down")]), thread_m1_m2, 6000)


def test_thread_with_any_failed_chunk_counts_as_failed(long_thread):
    r1 = json.dumps({"summary": {"text": "앞부분", "refs": ["m0"]}, "decisions": [],
                     "open_issues": [], "todos": []}, ensure_ascii=False)
    s = summarize_thread(FakeLLM([r1, "깨짐", "또 깨짐"]), long_thread, 1500)
    assert s is None


def test_thread_with_no_surviving_items_counts_as_failed(thread_m1_m2):
    bad = json.dumps({"summary": {"text": "지어냄", "refs": ["m999"]}, "decisions": [],
                      "open_issues": [], "todos": []}, ensure_ascii=False)
    s, dropped = summarize_thread_with_stats(FakeLLM([bad]), thread_m1_m2, 6000)
    assert s is None and dropped == 1


def test_bad_request_fails_only_that_thread(thread_m1_m2):
    from meeting.llm import LLMRequestError
    assert summarize_thread(FakeLLM([LLMRequestError("context too long")]), thread_m1_m2, 6000) is None
