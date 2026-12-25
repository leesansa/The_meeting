from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, insert, select, update

from meeting.channels import sync_channels
from meeting.db.tables import access_log, channels, digests, people
from meeting.domain import ChannelInfo, UserProfile
from meeting.identity import ensure_identity
from meeting.messages import upsert_messages
from tests.test_messages import make_msg
from tests.webapp_client import last_log, make_client, viewer_client, viewer_id

BODY = {"person_id": None, "start": "2026-12-14", "end": "2026-12-20",
        "platforms": [], "channel_ids": [], "keyword": "배포"}


@pytest.fixture
def none_client(sessions):
    return make_client(sessions, "none@x.com")


@pytest.fixture
def seeded_message(session):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev"), ChannelInfo("C2", "abc")])
    channel_id = session.scalar(select(channels.c.id).where(channels.c.name == "dev"))
    author = ensure_identity(session, "slack", UserProfile("U1", "Kim", "kim@x.com"))
    upsert_messages(session, channel_id, [(make_msg("1", "배포 완료"), author)])
    session.commit()


def test_options_sorted_by_name(viewer_client, seeded_message):
    data = viewer_client.get("/api/search-options").json()
    assert data["people"] == [{"id": 2, "name": "Kim", "email": "kim@x.com"},
                              {"id": 1, "name": "Viewer", "email": "viewer@x.com"}]
    assert data["channels"] == [{"id": 2, "platform": "slack", "name": "abc"},
                                {"id": 1, "platform": "slack", "name": "dev"}]


def test_search_returns_kst_and_is_logged(viewer_client, session, seeded_message):
    r = viewer_client.post("/api/messages/search", json=BODY).json()
    assert r["limit"] == 500
    assert r["rows"] == [{"id": 1, "created_at": "2026-12-18T12:00:00+09:00", "platform": "slack",
                          "channel_name": "dev", "author_name": "Kim", "body": "배포 완료",
                          "permalink": "https://acme.slack.com/archives/C1/p1"}]
    assert last_log(session) == ("search", BODY)


def test_export_is_csv_and_logged(viewer_client, session, seeded_message):
    r = viewer_client.post("/api/messages/export", json=BODY)
    assert r.content.startswith("\ufeff".encode())
    assert "배포 완료" in r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert "messages.csv" in r.headers["content-disposition"]
    assert last_log(session) == ("export_csv", BODY)


@pytest.mark.parametrize("method,path,content", [
    ("POST", "/api/messages/search", "배포 완료"),
    ("POST", "/api/messages/export", "배포 완료"),
    ("GET", "/api/digests", "# 자료"),
])
def test_log_commit_failure_withholds_results(
    viewer_client, seeded_message, seeded_digest, sessions, session, method, path, content
):
    @event.listens_for(sessions, "before_commit")
    def fail_log_commit(s):
        if s.scalar(select(access_log.c.id)):
            raise RuntimeError("조회 기록 커밋 실패")

    client = TestClient(viewer_client.app, raise_server_exceptions=False, headers={"X-Meeting-Request": "1"})
    r = client.request(method, path, json=BODY if method == "POST" else None)
    assert r.status_code == 500
    assert content not in r.text
    assert "content-disposition" not in r.headers
    assert session.scalar(select(access_log.c.id)) is None


@pytest.mark.parametrize("action", ["search", "export"])
@pytest.mark.parametrize("field,value,status", [
    ("start", "0001-01-01", 422),
    ("start", "0001-01-02", 200),
    ("end", "9999-12-30", 200),
    ("end", "9999-12-31", 422),
])
def test_period_boundaries(viewer_client, action, field, value, status):
    r = viewer_client.post(f"/api/messages/{action}", json=BODY | {field: value})
    assert r.status_code == status


def test_reversed_period_is_rejected(viewer_client):
    assert viewer_client.post("/api/messages/search", json=BODY | {"start": "2026-12-21"}).status_code == 422


@pytest.mark.parametrize("invalid", [{"keyword": "가" * 201}, {"platforms": ["other"]}])
def test_invalid_filters_are_rejected(viewer_client, invalid):
    assert viewer_client.post("/api/messages/export", json=BODY | invalid).status_code == 422


@pytest.mark.parametrize("method,path", [("GET", "/api/search-options"), ("POST", "/api/messages/search"),
                                         ("POST", "/api/messages/export"), ("GET", "/api/digests")])
def test_no_role_is_forbidden(none_client, method, path):
    assert none_client.request(method, path, json=BODY if method == "POST" else None).status_code == 403


def test_revoked_viewer_is_blocked_on_next_request(viewer_client, session):
    assert viewer_client.get("/api/search-options").status_code == 200
    session.execute(update(people).where(people.c.email == "viewer@x.com").values(role="none"))
    session.commit()
    assert viewer_client.get("/api/search-options").status_code == 403


@pytest.fixture
def seeded_digest(session):
    end = datetime(2026, 12, 20)
    session.execute(insert(digests).values(week_start=date(2026, 12, 14), period_end=end,
                                           content_md="# 자료", model="m", notion_page_id="ab-cd",
                                           created_at=end, updated_at=end))
    session.commit()


@pytest.mark.parametrize("with_header", [True, False])
def test_head_digests_is_rejected_without_logging(viewer_client, session, with_header):
    if not with_header:
        del viewer_client.headers["X-Meeting-Request"]
    response = viewer_client.head("/api/digests")
    assert response.status_code == 405
    assert response.content == b""
    assert session.scalar(select(access_log.c.id)) is None


def test_digests_are_logged(viewer_client, session, seeded_digest):
    assert viewer_client.get("/api/digests").json() == [
        {"id": 1, "week_start": "2026-12-14", "period_end": "2026-12-20T09:00:00+09:00",
         "model": "m", "notion_url": "https://www.notion.so/abcd", "content_md": "# 자료"}]
    assert last_log(session) == ("view_digests", {})
