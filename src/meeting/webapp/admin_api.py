"""관리자용 채널, 권한, 계정 연결, 기록 API."""
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from meeting import jobs
from meeting.auth import Role, apply_role_change, require_admin, role_list
from meeting.channels import apply_channel_toggle, sync_channels
from meeting.db.tables import access_log, channels, collection_state, people
from meeting.identity import apply_identity_link, link_candidates
from meeting.job_runs import job_health_warnings, recent_runs
from meeting.messages import to_kst
from meeting.webapp import deps

router = APIRouter(prefix="/admin")
Admin = Annotated[deps.User, Depends(deps.require_admin_user)]


class ChannelToggle(BaseModel):
    expected: bool
    enabled: bool


class RoleSearch(BaseModel):
    query: str


class RoleChange(BaseModel):
    expected: Role
    role: Role


class IdentityLink(BaseModel):
    expected_person_id: int | None
    person_id: int | None


@contextmanager
def _admin_change():
    try:
        yield
    except PermissionError as exc:
        raise HTTPException(403) from exc


def _lock_people(session, actor_id, target_id):
    # 서로의 권한이나 계정 연결을 바꿔도 관리자 검사와 외래 키 검사가 같은 순서로 잠그게 한다.
    for key in sorted({actor_id, target_id}):
        if session.scalar(select(people.c.id).where(people.c.id == key).with_for_update()) is None:
            if key == actor_id:
                raise HTTPException(403)
            return False
    return True


@router.get("/channels")
def list_channels(request: Request, session: deps.DbSession, user: Admin):
    rows = session.execute(
        select(channels.c.id, channels.c.platform, channels.c.name, channels.c.enabled,
               collection_state.c.last_run_at, collection_state.c.last_error)
        .outerjoin(collection_state, collection_state.c.channel_id == channels.c.id)
        .order_by(channels.c.platform, channels.c.name))
    return {"platforms": jobs.configured_platforms(request.app.state.settings),
            "channels": [dict(r._mapping, last_run_at=to_kst(r.last_run_at) if r.last_run_at else None)
                         for r in rows]}


@router.post("/channels/sync/{platform}", status_code=204)
def sync(platform: str, request: Request, session: deps.DbSession, user: Admin):
    settings = request.app.state.settings
    if platform not in jobs.configured_platforms(settings):
        raise HTTPException(404)

    # 설정으로 처음 부여된 관리자 권한도 확정하고 외부 요청 동안 연결을 반환한다.
    session.commit()
    try:
        infos = jobs.make_collector(platform, settings).list_channels()
    except Exception as exc:
        reason = str(exc) or type(exc).__name__
        for token in (settings.slack_bot_token, settings.discord_bot_token,
                      settings.notion_reader_token, settings.notion_token):
            if token:
                reason = reason.replace(token, "***")
        raise HTTPException(502, f"채널 목록을 가져오지 못했습니다: {reason}") from None

    with _admin_change():
        require_admin(session, (user.person_id, user.role))
        sync_channels(session, platform, infos)


@router.patch("/channels/{id}", status_code=204)
def toggle_channel(id: int, body: ChannelToggle, session: deps.DbSession, user: Admin):
    with _admin_change():
        if not apply_channel_toggle(session, (user.person_id, user.role), id,
                                    expected=body.expected, enabled=body.enabled):
            raise HTTPException(409)


@router.post("/roles/search")
def search_roles(body: RoleSearch, session: deps.DbSession, user: Admin):
    return [r._mapping for r in role_list(session, body.query)]


@router.patch("/people/{id}/role", status_code=204)
def change_role(id: int, body: RoleChange, session: deps.DbSession, user: Admin):
    # 자동 승격으로 먼저 잡은 본인 행의 잠금을 풀고 ID 순으로 다시 잠근다.
    session.commit()
    with _admin_change():
        _lock_people(session, user.person_id, id)
        if not apply_role_change(session, (user.person_id, user.role), id, body.expected, body.role):
            raise HTTPException(409)


@router.get("/identities")
def identities(session: deps.DbSession, user: Admin):
    rows = session.execute(select(people.c.id, people.c.name, people.c.email).order_by(people.c.name))
    return {"people": rows.mappings().all(), "candidates": link_candidates(session)}


@router.patch("/identities/{id}", status_code=204)
def link_identity(id: int, body: IdentityLink, session: deps.DbSession, user: Admin):
    # 권한 변경과 마찬가지로 자동 승격과 계정 연결을 별도 트랜잭션으로 처리한다.
    session.commit()
    with _admin_change():
        if body.person_id is not None and not _lock_people(session, user.person_id, body.person_id):
            raise HTTPException(404)
        if not apply_identity_link(session, (user.person_id, user.role), id,
                                   expected_person_id=body.expected_person_id, person_id=body.person_id):
            raise HTTPException(409)


@router.get("/logs")
def logs(session: deps.DbSession, user: Admin):
    rows = session.execute(
        select(access_log.c.id, access_log.c.created_at, people.c.name, access_log.c.action, access_log.c.params)
        .join(people, people.c.id == access_log.c.person_id)
        .order_by(access_log.c.created_at.desc(), access_log.c.id.desc()).limit(100))
    return [dict(r._mapping, created_at=to_kst(r.created_at)) for r in rows]


@router.get("/runs")
def runs(request: Request, session: deps.DbSession, user: Admin):
    enabled = bool(request.app.state.settings.schedule_digest_cron)
    return {"warnings": job_health_warnings(session, datetime.now(UTC), digest_enabled=enabled),
            "runs": [dict(r._mapping, started_at=to_kst(r.started_at),
                          finished_at=to_kst(r.finished_at) if r.finished_at else None)
                     for r in recent_runs(session)]}
