from datetime import date

from meeting.digest.notion import NotionPublisher
from tests.fakes import FakeNotion


def blocks(n):
    return [{"object": "block", "type": "paragraph",
             "paragraph": {"rich_text": [{"type": "text", "text": {"content": f"b{i}"}}]}} for i in range(n)]


def pub(fake, slept=None):
    return NotionPublisher(fake, "db1", sleep=(slept.append if slept is not None else (lambda s: None)))


def test_create_new_page_in_batches_of_100():
    fake = FakeNotion()
    pid = pub(fake).publish("주간 회의 자료 (2026-12-14 ~ 12-20)", date(2026, 12, 14), blocks(250), None)
    assert fake.pages[pid]["parent"] == {"database_id": "db1"}
    assert fake.append_batches(pid) == [100, 100, 50]
    props = fake.pages[pid]["properties"]
    assert props["주 시작"] == {"date": {"start": "2026-12-14"}}


def test_republish_same_week_replaces_blocks_on_same_page():
    fake = FakeNotion()
    pid = pub(fake).publish("t", date(2026, 12, 14), blocks(3), None)
    pid2 = pub(fake).publish("t2", date(2026, 12, 14), blocks(2), pid)
    assert pid2 == pid and len(fake.children(pid)) == 2 and len(fake.pages) == 1


def test_archived_page_is_recreated():
    fake = FakeNotion()
    pid = pub(fake).publish("t", date(2026, 12, 14), blocks(1), None)
    fake.pages[pid]["archived"] = True
    assert pub(fake).publish("t", date(2026, 12, 14), blocks(1), pid) != pid


def test_missing_page_is_recreated():
    fake = FakeNotion()
    assert pub(fake).publish("t", date(2026, 12, 14), blocks(1), "gone") in fake.pages


def test_rate_limited_is_retried():
    fake = FakeNotion(fail_first_create_with="rate_limited")
    slept = []
    pid = pub(fake, slept).publish("t", date(2026, 12, 14), blocks(1), None)
    assert pid in fake.pages and 1 in slept


def test_page_id_is_reported_before_remaining_batches_are_appended():
    import pytest
    fake = FakeNotion(fail_next_append_with="validation_error")
    seen = []
    with pytest.raises(Exception):
        pub(fake).publish("t", date(2026, 12, 14), blocks(150), None, on_created=seen.append)
    assert seen and seen[0] in fake.pages
