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


# --- Task 3: 댓글 ---
def test_comments_on_recent_pages_with_author_and_discussion_link():
    ws = channel_ws()
    ws.add_page("p-1", "P1", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    ws.add_comment("p-1", "c-new", "u-lee", "수요일|에 배포", at=NEW + timedelta(hours=1), discussion_id="d-1-x")
    ws.add_comment("p-1", "c-old", "u-lee", "예전", at=OLD, discussion_id="d-0")
    r = collector(ws).collect("p-a", OLDEST, [])
    comments = [m for m in r.messages if m.kind == "comment"]
    assert [m.body for m in comments] == ["수요일에 배포"]
    c = comments[0]
    assert c.source_id == "c-new" and c.thread_key == "p-1" and c.author_external_id == "u-lee"
    assert c.permalink == ws.pages["p-1"]["url"] + "?d=d1x" and c.channel_external_id == "p-a"
    assert r.scanned_threads == set()


def test_follow_threads_recheck_comments_on_old_pages():
    ws = channel_ws()
    ws.add_page("p-3", "P3", parent=("page_id", "p-a"), created_by="u-kim", created_at=OLD)
    ws.add_comment("p-3", "c-1", "u-kim", "새 의견", at=NEW, discussion_id="d-3")
    r = collector(ws).collect("p-a", OLDEST, ["p-3"])
    assert [m.body for m in r.messages] == ["새 의견"]


def test_follow_thread_of_other_channel_is_ignored():
    ws = channel_ws()
    ws.add_page("p-x", "X", parent=("page_id", "p-b"), created_by="u-kim", created_at=OLD)
    ws.add_comment("p-x", "c-x", "u-kim", "남의 채널", at=NEW, discussion_id="d-x")
    collector(ws).collect("p-a", OLDEST, ["p-x"])
    assert ("comments.list", {"block_id": "p-x"}) not in ws.calls


def test_bot_comments_are_skipped():
    ws = channel_ws()
    ws.add_page("p-1", "P1", parent=("page_id", "p-a"), created_by="u-kim", created_at=OLD,
                edited_at=NEW)
    ws.add_comment("p-1", "c-b", "u-bot", "자동 알림", at=NEW, discussion_id="d-b")
    assert all(m.kind != "comment" for m in collector(ws).collect("p-a", OLDEST, []).messages)


# --- 최종 검토에서 나온 문제 ---
def test_comment_list_not_found_skips_only_that_page():
    ws = channel_ws()
    ws.add_page("p-1", "P1", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    ws.add_page("p-2", "P2", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    ws.add_comment("p-2", "c-2", "u-lee", "남는 댓글", at=NEW, discussion_id="d-2")
    ws.comment_errors["p-1"] = "object_not_found"  # 검색 뒤에 휴지통으로 갔거나 공유가 풀린 페이지
    assert bodies(collector(ws).collect("p-a", OLDEST, [])) == ["[생성] P1", "[생성] P2", "남는 댓글"]


def test_missing_comment_capability_is_a_clear_error():
    ws = channel_ws()
    ws.add_page("p-1", "P1", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    ws.comment_errors["p-1"] = "restricted_resource"
    with pytest.raises(RuntimeError, match="댓글 읽기"):
        collector(ws).collect("p-a", OLDEST, [])


def test_channel_that_is_no_longer_top_level_is_an_error():
    ws = channel_ws()
    ws.add_page("p-a1", "A1", parent=("page_id", "p-a"), created_by="u-kim", created_at=OLD)
    ws.add_page("p-x", "X", parent=("page_id", "p-a1"), created_by="u-kim", created_at=NEW)
    # p-a1을 먼저 채널로 켰는데, 나중에 그 위의 p-a가 공유된 경우
    with pytest.raises(RuntimeError, match="'A'"):
        collector(ws).collect("p-a1", OLDEST, [])


def test_channel_that_cannot_be_seen_is_an_error():
    ws = channel_ws()
    ws.hide("p-b")
    with pytest.raises(RuntimeError, match="볼 수 없습니다"):
        collector(ws).collect("p-b", OLDEST, [])


def test_recent_pages_stops_without_cursor():
    ws = base_ws()  # 모든 페이지가 기준 시각보다 새로워야 검색을 계속 넘긴다
    ws.add_page("p-a", "A", parent=("workspace", ""), created_by="u-kim", created_at=NEW)
    ws.add_page("p-new", "새 글", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    real = ws.client.search

    def broken_search(**kw):
        r = real(**kw)
        return {**r, "has_more": True, "next_cursor": None}

    ws.client.search = broken_search
    calls = []
    real_count = ws.count

    def guarded(**kw):
        calls.append(1)
        if len(calls) > 5:
            raise AssertionError("search loops forever")
        return broken_search(**kw)

    ws.client.search = guarded
    collector(ws).collect("p-a", OLDEST, [])
    assert len(calls) == 1 and real_count("search") == 1


# --- 미뤄둔 문제 정리: 사용자 권한, 댓글 수정·첨부, 가짜 Notion ---
def test_missing_user_capability_is_a_clear_error():
    ws = base_ws()
    ws.users_restricted = True
    with pytest.raises(RuntimeError, match="사용자 정보 읽기"):
        collector(ws).user_profile("u-kim")


def test_deleted_user_falls_back_to_id():
    p = collector(base_ws()).user_profile("u-gone")
    assert p.display_name == "u-gone" and p.email is None


def _comment_ws(**kw):
    ws = channel_ws()
    ws.add_page("p-1", "P1", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    ws.add_comment("p-1", "c-1", "u-lee", kw.pop("text", "의견"), at=NEW, discussion_id="d-1", **kw)
    return ws


def _comment(ws):
    return next(m for m in collector(ws).collect("p-a", OLDEST, []).messages if m.kind == "comment")


def test_edited_comment_sets_edited_at():
    m = _comment(_comment_ws(edited_at=NEW + timedelta(hours=2)))
    assert m.edited_at == NEW + timedelta(hours=2)
    assert _comment(_comment_ws()).edited_at is None


def test_attachment_only_comment_has_placeholder_body():
    assert _comment(_comment_ws(text="", attachments=2)).body == "[첨부 2개]"


def test_comment_with_text_and_attachment():
    assert _comment(_comment_ws(text="자료 첨부합니다", attachments=1)).body == "자료 첨부합니다 [첨부 1개]"


def test_fake_matches_api_shapes():
    from meeting.collectors.notion import _dt
    ws = channel_ws()
    assert ws.pages["p-a"]["created_time"].endswith(".000Z")
    assert _dt(ws.pages["p-a"]["created_time"]) == OLD
    ws.hide("p-b")
    with pytest.raises(Exception) as err:
        ws.client.comments.list(block_id="p-b")
    assert err.value.code == "object_not_found"


def test_old_comment_edited_recently_is_collected():
    ws = channel_ws()
    ws.add_page("p-1", "P1", parent=("page_id", "p-a"), created_by="u-kim", created_at=NEW)
    ws.add_comment("p-1", "c-1", "u-lee", "고친 의견", at=OLD, discussion_id="d-1", edited_at=NEW)
    m = _comment(ws)
    assert m.body == "고친 의견" and m.created_at == OLD and m.edited_at == NEW
