from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from unittest.mock import Mock

import pytest
from sqlalchemy import event, insert, select, update

from meeting import jobs
from meeting.channels import sync_channels
from meeting.db.tables import channels, collection_state, people
from meeting.domain import ChannelInfo, UserProfile
from meeting.identity import ensure_identity
from meeting.job_runs import finish_run, start_run
from meeting.webapp import deps
from tests.webapp_client import last_log, make_client, viewer_client, viewer_id


@pytest.fixture
def admin_client(sessions, session):
    session.execute(insert(people).values(email="admin@x.com", name="Admin", role="admin"))
    session.commit()
    return make_client(sessions, "admin@x.com", slack_bot_token="fake-secret",
                       discord_bot_token="", notion_reader_token="", schedule_digest_cron="")


@pytest.fixture(autouse=True)
def collector(monkeypatch):
    fake = Mock()
    fake.list_channels.return_value = [ChannelInfo("C1", "dev")]
    monkeypatch.setattr(jobs, "make_collector", lambda platform, settings: fake)
    return fake


@pytest.fixture
def channel_id(session):
    sync_channels(session, "slack", [ChannelInfo("C1", "dev")])
    session.commit()
    return session.scalar(select(channels.c.id))


def test_toggle_channel_then_conflict(admin_client, channel_id):
    url, body = f"/api/admin/channels/{channel_id}", {"expected": False, "enabled": True}
    assert admin_client.patch(url, json=body).status_code == 204
    assert admin_client.patch(url, json=body).status_code == 409


def test_role_change_is_logged(admin_client, session, viewer_id):
    r = admin_client.patch(f"/api/admin/people/{viewer_id}/role", json={"expected": "viewer", "role": "none"})
    assert r.status_code == 204
    assert last_log(session) == ("set_role", {"target_person_id": viewer_id, "role": "none"})
    log, = admin_client.get("/api/admin/logs").json()
    assert log["created_at"].endswith("+09:00")
    assert log["name"] == "Admin"
    assert admin_client.post("/api/admin/roles/search", json={"query": "view"}).json() == [
        {"id": viewer_id, "name": "Viewer", "email": "viewer@x.com", "role": "none"}]


@pytest.mark.parametrize("path", ["channels", "identities", "logs", "runs"])
def test_viewer_cannot_read_admin(viewer_client, path):
    assert viewer_client.get(f"/api/admin/{path}").status_code == 403


@pytest.mark.parametrize("method,path,body", [
    ("POST", "channels/sync/slack", None),
    ("POST", "roles/search", {"query": ""}),
    ("PATCH", "channels/1", {"expected": False, "enabled": True}),
    ("PATCH", "people/1/role", {"expected": "viewer", "role": "admin"}),
    ("PATCH", "identities/1", {"expected_person_id": None, "person_id": 1}),
])
def test_viewer_forbidden(viewer_client, method, path, body):
    assert viewer_client.request(method, "/api/admin/" + path, json=body).status_code == 403


def test_link_identity(admin_client, session, viewer_id):
    key = ensure_identity(session, "discord", UserProfile("U1", "Kim", None))
    session.commit()
    data = admin_client.get("/api/admin/identities").json()
    assert data["candidates"] == [{"identity_id": key, "platform": "discord", "display_name": "Kim",
                                   "external_id": "U1", "person_id": None, "message_count": 0}]
    assert viewer_id in [p["id"] for p in data["people"]]
    url = f"/api/admin/identities/{key}"
    body = {"expected_person_id": None, "person_id": viewer_id}
    assert admin_client.patch(url, json=body | {"person_id": 999}).status_code == 404
    assert admin_client.patch(url, json=body).status_code == 204
    assert admin_client.patch(url, json=body).status_code == 409
    assert admin_client.patch(url, json={"expected_person_id": viewer_id, "person_id": None}).status_code == 204


def test_sync(admin_client, sessions, collector):
    opened = []
    event.listen(sessions, "after_begin", lambda s, *args: opened.append(s))

    def fetch():
        assert len(opened) == 1 and not opened[0].in_transaction()
        return [ChannelInfo("C1", "dev")]

    collector.list_channels.side_effect = fetch
    assert admin_client.post("/api/admin/channels/sync/slack").status_code == 204
    assert opened[0] is opened[1]
    assert admin_client.get("/api/admin/channels").json() == {
        "platforms": ["slack"], "channels": [{"id": 1, "platform": "slack", "name": "dev",
                                              "enabled": False, "last_run_at": None, "last_error": None}]}


def test_revoked_during_sync(admin_client, collector, session):
    def revoke():
        session.execute(update(people).values(role="none"))
        session.commit()
        return [ChannelInfo("C1", "dev")]

    collector.list_channels.side_effect = revoke
    assert admin_client.post("/api/admin/channels/sync/slack").status_code == 403
    assert session.scalar(select(channels.c.id)) is None


def test_sync_error(admin_client, collector):
    assert admin_client.post("/api/admin/channels/sync/notion").status_code == 404
    collector.list_channels.assert_not_called()
    collector.list_channels.side_effect = RuntimeError("invalid_auth: fake-secret")
    r = admin_client.post("/api/admin/channels/sync/slack")
    assert r.status_code == 502
    assert "채널 목록을 가져오지 못했습니다: invalid_auth" in r.json()["detail"]
    assert "fake-secret" not in r.text


def test_times_and_warnings(admin_client, session, channel_id):
    now = datetime(2026, 12, 18, 3, tzinfo=UTC)
    session.execute(insert(collection_state).values(channel_id=channel_id, last_run_at=now.replace(tzinfo=None)))
    run_id = start_run(session, "daily", now)
    finish_run(session, run_id, now, "ok", "완료")
    stamp = "2026-12-18T12:00:00+09:00"
    assert admin_client.get("/api/admin/channels").json()["channels"][0]["last_run_at"] == stamp
    data = admin_client.get("/api/admin/runs").json()
    assert data["runs"] == [{"id": run_id, "job": "daily", "started_at": stamp, "finished_at": stamp,
                             "status": "ok", "summary": "완료"}]
    assert all("주간 자료" not in w for w in data["warnings"])


@pytest.mark.parametrize("bootstrap,change", [(False, "role"), (True, "role"), (True, "identity")])
def test_cross_admin_change(admin_client, viewer_id, session, sessions, monkeypatch, bootstrap, change):
    if bootstrap:
        session.execute(update(people).values(role="viewer"))
        emails = frozenset({"admin@x.com", "viewer@x.com"})
        admin_client = make_client(sessions, "admin@x.com", admin_emails=emails)
        other = make_client(sessions, "viewer@x.com", admin_emails=emails)
    else:
        session.execute(update(people).where(people.c.id == viewer_id).values(role="admin"))
        other = make_client(sessions, "viewer@x.com")
    admin_id = session.scalar(select(people.c.id).where(people.c.email == "admin@x.com"))
    if change == "identity":
        left = ensure_identity(session, "discord", UserProfile("U1", "Kim", None))
        right = ensure_identity(session, "discord", UserProfile("U2", "Lee", None))
    session.commit()

    # 양쪽 모두 자동 승격까지 끝내야 첫 요청이 상대방 행의 잠금을 시도할 수 있다.
    ready = Barrier(2, timeout=5)
    resolve = deps.resolve_role

    def together(db, *args):
        if bootstrap:
            # 기본 격리 수준에서는 첫 upsert의 PK 끝 갭 잠금이 두 번째 승격부터 막는다.
            db.connection(execution_options={"isolation_level": "READ COMMITTED"})
        actor = resolve(db, *args)
        ready.wait()
        return actor

    monkeypatch.setattr(deps, "resolve_role", together)
    with ThreadPoolExecutor(max_workers=2) as pool:
        if change == "role":
            body = {"expected": "admin", "role": "none"}
            first = pool.submit(admin_client.patch, f"/api/admin/people/{viewer_id}/role", json=body)
            second = pool.submit(other.patch, f"/api/admin/people/{admin_id}/role", json=body)
            expected = [204, 403]
        else:
            first = pool.submit(admin_client.patch, f"/api/admin/identities/{left}",
                                json={"expected_person_id": None, "person_id": viewer_id})
            second = pool.submit(other.patch, f"/api/admin/identities/{right}",
                                 json={"expected_person_id": None, "person_id": admin_id})
            expected = [204, 204]
        assert sorted([first.result().status_code, second.result().status_code]) == expected


def test_header_required(admin_client, collector):
    del admin_client.headers["X-Meeting-Request"]
    assert admin_client.post("/api/admin/channels/sync/slack").status_code == 403
    collector.list_channels.assert_not_called()
