from datetime import UTC, datetime, timedelta

import pytest

from meeting.collectors.notion import NotionCollector, norm_id
from meeting.config import Settings
from meeting.notion_api import NotionCaller
from tests.notion_fake_workspace import FakeWorkspace

OLDEST = datetime(2026, 12, 14, 0, 0, tzinfo=UTC)
OLD = OLDEST - timedelta(days=60)
NEW = OLDEST + timedelta(days=2)


def collector(ws, exclude=()):
    return NotionCollector(ws.client, NotionCaller(sleep=lambda s: None), exclude_ids=exclude)


def base_ws():
    ws = FakeWorkspace()
    ws.add_user("u-kim", "김민수", email="Kim@Acme.com")
    ws.add_user("u-lee", "이지은")
    ws.add_user("u-bot", "자동화", bot=True)
    return ws


def test_channels_are_top_level_shared_objects_only():
    ws = base_ws()
    ws.add_page("p-a", "A", parent=("workspace", ""), created_by="u-kim", created_at=OLD)
    ws.add_page("p-a1", "A1", parent=("page_id", "p-a"), created_by="u-kim", created_at=OLD)
    ws.add_page("p-h", "H", parent=("workspace", ""), created_by="u-kim", created_at=OLD)
    ws.hide("p-h")
    ws.add_page("p-b", "B", parent=("page_id", "p-h"), created_by="u-kim", created_at=OLD)
    ws.add_database("d-d", "D", parent=("workspace", ""), data_source_id="ds-d")
    ws.add_page("p-r", "R", parent=("data_source_id", "ds-d"), created_by="u-kim", created_at=OLD)
    names = {c.name for c in collector(ws).list_channels()}
    assert names == {"A", "B", "[DB] D"}


def test_page_under_block_inherits_block_parent():
    ws = base_ws()
    ws.add_page("p-a", "A", parent=("workspace", ""), created_by="u-kim", created_at=OLD)
    ws.add_block("b-1", ("page_id", "p-a"))
    ws.add_page("p-c", "C", parent=("block_id", "b-1"), created_by="u-kim", created_at=OLD)
    assert {c.name for c in collector(ws).list_channels()} == {"A"}


def test_digest_database_and_trashed_pages_are_excluded():
    ws = base_ws()
    ws.add_database("d-digest", "주간 자료", parent=("workspace", ""), data_source_id="ds-g")
    ws.add_page("p-t", "휴지통", parent=("workspace", ""), created_by="u-kim", created_at=OLD, in_trash=True)
    ws.add_page("p-a", "A", parent=("workspace", ""), created_by="u-kim", created_at=OLD)
    assert [c.name for c in collector(ws, exclude=["ddigest"]).list_channels()] == ["A"]


def test_norm_id_drops_hyphens_and_case():
    assert norm_id("AB-cd-12") == "abcd12"


def test_reader_token_required():
    with pytest.raises(ValueError, match="MEETING_NOTION_READER_TOKEN"):
        NotionCollector.from_settings(Settings(database_url="x", _env_file=None))


# --- Task 2: 생성·수정 기록 ---
def channel_ws():
    ws = base_ws()
    ws.add_page("p-a", "A", parent=("workspace", ""), created_by="u-kim", created_at=OLD)
    ws.add_page("p-b", "B", parent=("workspace", ""), created_by="u-kim", created_at=OLD)
    return ws


def bodies(result):
    return sorted(m.body for m in result.messages)


def test_created_and_edited_records_for_pages_in_channel():
    ws = channel_ws()
    ws.add_page("p-1", "P1", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    ws.add_page("p-2", "P2", parent=("page_id", "p-a"), created_by="u-kim", last_edited_by="u-lee",
                created_at=OLD, edited_at=NEW + timedelta(hours=1))
    r = collector(ws).collect("p-a", OLDEST, [])
    assert bodies(r) == ["[생성] P1", "[수정] P2"] and r.scanned_threads == set()
    by = {m.body: m for m in r.messages}
    p2 = by["[수정] P2"]
    assert p2.author_external_id == "u-lee" and by["[생성] P1"].author_external_id == "u-kim"
    assert p2.source_id == f"p-2:edited:{ws.pages['p-2']['last_edited_time']}"
    assert p2.thread_key == "p-2" and p2.kind == "page_edit" and p2.channel_external_id == "p-a"
    assert p2.permalink == ws.pages["p-2"]["url"] and p2.created_at == NEW + timedelta(hours=1)


def test_pages_of_other_channels_and_old_pages_are_not_returned():
    ws = channel_ws()
    ws.add_page("p-x", "X", parent=("page_id", "p-b"), created_by="u-kim", created_at=NEW)
    ws.add_page("p-o", "O", parent=("page_id", "p-a"), created_by="u-kim", created_at=OLD)
    assert collector(ws).collect("p-a", OLDEST, []).messages == []


def test_nested_shared_page_belongs_to_top_channel_only():
    ws = channel_ws()
    ws.add_page("p-a1", "A1", parent=("page_id", "p-a"), created_by="u-kim", created_at=OLD)
    ws.add_page("p-a2", "A2", parent=("page_id", "p-a1"), created_by="u-kim", created_at=NEW)
    c = collector(ws)
    assert bodies(c.collect("p-a", OLDEST, [])) == ["[생성] A2"]
    assert "A1" not in {x.name for x in c.list_channels()}


def test_database_rows_belong_to_database_channel():
    ws = channel_ws()
    ws.add_database("d-d", "D", parent=("workspace", ""), data_source_id="ds-d")
    ws.add_page("p-r", "R", parent=("data_source_id", "ds-d"), created_by="u-kim", created_at=NEW)
    assert bodies(collector(ws).collect("d-d", OLDEST, [])) == ["[생성] R"]


def test_bot_edits_and_trashed_pages_are_skipped():
    ws = channel_ws()
    ws.add_page("p-1", "봇", parent=("page_id", "p-a"), created_by="u-bot", created_at=NEW)
    ws.add_page("p-2", "버림", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW, in_trash=True)
    assert collector(ws).collect("p-a", OLDEST, []).messages == []


def test_digest_database_rows_never_collected():
    ws = channel_ws()
    ws.add_database("d-g", "주간 자료", parent=("page_id", "p-a"), data_source_id="ds-g")
    ws.add_page("p-w", "주간 회의 자료 (12-14)", parent=("data_source_id", "ds-g"), created_by="u-kim",
                created_at=NEW)
    assert collector(ws, exclude=["d-g"]).collect("p-a", OLDEST, []).messages == []


def test_user_profile_with_and_without_email():
    c = collector(base_ws())
    kim = c.user_profile("u-kim")
    assert (kim.display_name, kim.email) == ("김민수", "Kim@Acme.com")
    assert c.user_profile("u-lee").email is None
    assert c.user_profile("u-none") == type(kim)("u-none", "u-none", None)


def test_search_results_shared_between_channel_collects():
    ws = channel_ws()
    ws.add_page("p-1", "P1", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    c = collector(ws)
    c.collect("p-a", OLDEST, [])
    once = ws.count("search")
    c.collect("p-b", OLDEST, [])
    assert ws.count("search") == once
