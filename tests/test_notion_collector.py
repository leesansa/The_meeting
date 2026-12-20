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
