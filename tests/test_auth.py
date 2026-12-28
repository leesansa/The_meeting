import pytest
from sqlalchemy import insert, select, update

from meeting.auth import Role, apply_role_change, can_view, log_access, login_email, resolve_role
from meeting.config import Settings
from meeting.db.tables import access_log, people


@pytest.fixture
def kim_viewer(session):
    session.execute(insert(people).values(email="kim@x.com", name="김민수", role="viewer"))
    return resolve_role(session, "kim@x.com", frozenset())


@pytest.mark.parametrize("change", [{"role": "viewer"}, {"is_active": False}])
def test_stale_admin_cannot_change_roles(session, boss_admin, kim_viewer, change):
    session.execute(update(people).where(people.c.id == boss_admin[0]).values(**change))
    with pytest.raises(PermissionError):
        apply_role_change(session, boss_admin, kim_viewer[0], Role.VIEWER, Role.ADMIN)
    assert session.scalar(select(access_log.c.id)) is None


def test_unknown_email_has_no_access(session):
    assert resolve_role(session, "nobody@x.com", frozenset())[1] is Role.NONE
    assert resolve_role(session, None, frozenset())[1] is Role.NONE


def test_admin_bootstrap_from_settings_case_insensitive(session):
    pid, role = resolve_role(session, "boss@x.com", frozenset({"Boss@X.com"}))
    assert role is Role.ADMIN and pid is not None


def test_page_permissions():
    assert not can_view(Role.NONE, "search")
    assert can_view(Role.VIEWER, "search") and not can_view(Role.VIEWER, "admin")
    assert can_view(Role.ADMIN, "admin")


def test_dev_login_ignored_in_prod():
    s = Settings(_env_file=None, database_url="x", env="prod", dev_login_email="dev@x.com")
    assert login_email("Real@X.com", s) == "real@x.com"
    assert login_email(None, s) is None
    assert login_email(None, s.model_copy(update={"env": "dev"})) == "dev@x.com"


def test_only_admin_can_set_role_and_it_is_logged(session, kim_viewer, boss_admin):
    with pytest.raises(PermissionError):
        apply_role_change(session, kim_viewer, boss_admin[0], Role.ADMIN, Role.NONE)
    assert apply_role_change(session, boss_admin, kim_viewer[0], Role.VIEWER, Role.NONE)
    assert resolve_role(session, "kim@x.com", frozenset())[1] is Role.NONE
    assert session.scalar(select(access_log.c.action)) == "set_role"


def test_inactive_person_has_no_access(session, kim_viewer):
    session.execute(update(people).values(is_active=False))
    assert resolve_role(session, "kim@x.com", frozenset())[1] is Role.NONE


def test_log_access_stores_korean_params(session, kim_viewer):
    log_access(session, kim_viewer[0], "search", {"keyword": "결제"})
    assert session.scalar(select(access_log.c.params)) == {"keyword": "결제"}


def test_oidc_login_requires_company_workspace_and_verified_email():
    from meeting.auth import oidc_identity_ok
    ok = {"email": "kim@x.com", "email_verified": True, "https://slack.com/team_id": "T1"}
    assert oidc_identity_ok(ok, "T1")
    assert not oidc_identity_ok({**ok, "https://slack.com/team_id": "T9"}, "T1")
    assert not oidc_identity_ok({**ok, "email_verified": False}, "T1")
    assert not oidc_identity_ok(ok, "")  # 회사 워크스페이스 ID가 설정되지 않으면 거부


def test_stale_role_change_is_not_applied(session, kim_viewer, boss_admin):
    # 다른 관리자가 이미 김민수의 권한을 회수함
    assert apply_role_change(session, boss_admin, kim_viewer[0], Role.VIEWER, Role.NONE)
    # 오래된 화면(김민수=viewer로 보던 화면)에서 온 변경은 적용되지 않는다
    assert apply_role_change(session, boss_admin, kim_viewer[0], Role.VIEWER, Role.ADMIN) is False
    assert resolve_role(session, "kim@x.com", frozenset())[1] is Role.NONE
    assert apply_role_change(session, boss_admin, kim_viewer[0], Role.NONE, Role.VIEWER) is True
    assert resolve_role(session, "kim@x.com", frozenset())[1] is Role.VIEWER


# --- 미뤄둔 문제 정리: 권한 목록 검색 ---
def _people(session):
    rows = [("a@x.com", "가나다", "viewer"), ("boss@x.com", "대표", "admin"),
            ("kim@x.com", "김Kim", "none"), ("kim2@x.com", "다른", "none"), ("lee@x.com", "이지은", "none")]
    for email, name, role in rows:
        session.execute(insert(people).values(email=email, name=name, role=role))


def test_role_list_empty_query_shows_only_privileged(session):
    from meeting.auth import role_list
    _people(session)
    assert [r.email for r in role_list(session, "")] == ["a@x.com", "boss@x.com"]


def test_role_list_search_matches_name_and_email_case_insensitive(session):
    from meeting.auth import role_list
    _people(session)
    assert sorted(r.email for r in role_list(session, "KIM")) == ["kim2@x.com", "kim@x.com"]
    assert [r.email for r in role_list(session, " 지은 ")] == ["lee@x.com"]


def test_role_list_limit(session):
    from meeting.auth import role_list
    _people(session)
    assert len(role_list(session, "x.com", limit=2)) == 2
