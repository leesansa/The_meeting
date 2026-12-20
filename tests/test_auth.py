import pytest
from sqlalchemy import insert, select, update

from meeting.auth import Role, can_view, log_access, login_email, resolve_role, set_role
from meeting.config import Settings
from meeting.db.tables import access_log, people


@pytest.fixture
def kim_viewer(session):
    session.execute(insert(people).values(email="kim@x.com", name="김민수", role="viewer"))
    return resolve_role(session, "kim@x.com", frozenset())


@pytest.fixture
def boss_admin(session):
    return resolve_role(session, "boss@x.com", frozenset({"boss@x.com"}))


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
    s = Settings(database_url="x", env="prod", dev_login_email="dev@x.com")
    assert login_email("Real@X.com", s) == "real@x.com"
    assert login_email(None, s) is None
    assert login_email(None, s.model_copy(update={"env": "dev"})) == "dev@x.com"


def test_only_admin_can_set_role_and_it_is_logged(session, kim_viewer, boss_admin):
    with pytest.raises(PermissionError):
        set_role(session, kim_viewer, boss_admin[0], Role.NONE)
    set_role(session, boss_admin, kim_viewer[0], Role.NONE)
    assert resolve_role(session, "kim@x.com", frozenset())[1] is Role.NONE
    assert session.scalar(select(access_log.c.action)) == "set_role"


def test_inactive_person_has_no_access(session, kim_viewer):
    session.execute(update(people).values(is_active=False))
    assert resolve_role(session, "kim@x.com", frozenset())[1] is Role.NONE


def test_log_access_stores_korean_params(session, kim_viewer):
    log_access(session, kim_viewer[0], "search", {"keyword": "결제"})
    assert session.scalar(select(access_log.c.params)) == {"keyword": "결제"}
