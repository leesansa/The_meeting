import pytest
from sqlalchemy import event, inspect
from sqlalchemy.exc import OperationalError

from meeting import __main__ as cli
from meeting.db import check
from meeting.db.engine import make_engine


def _by_name(results):
    return {r.name: r for r in results}


def _fail_when(engine, needle, message):
    """특정 SQL이 서버 오류로 실패하는 상황."""
    @event.listens_for(engine, "before_cursor_execute")
    def boom(conn, cursor, statement, parameters, context, many):
        if needle in statement:
            import pymysql
            raise OperationalError(statement, parameters, pymysql.err.OperationalError(1128, message))


@pytest.fixture
def own_engine(engine):
    e = make_engine(engine.url.render_as_string(hide_password=False))
    yield e
    e.dispose()


def test_all_checks_pass_on_local_mysql(own_engine):
    results = check.check_database(own_engine)
    assert [r.name for r in results] == ["접속", "암호화", "테이블 만들기", "한국어 검색"]
    assert all(r.ok for r in results), results
    assert not inspect(own_engine).has_table("_meeting_check")


def test_check_table_is_removed_even_when_search_fails(own_engine):
    _fail_when(own_engine, "MATCH", "boom")
    r = _by_name(check.check_database(own_engine))
    assert r["테이블 만들기"].ok and not r["한국어 검색"].ok
    assert not inspect(own_engine).has_table("_meeting_check")


def test_missing_ngram_is_a_readable_failure(own_engine):
    _fail_when(own_engine, "WITH PARSER ngram", "Function 'ngram' is not defined")
    r = _by_name(check.check_database(own_engine))
    assert not r["한국어 검색"].ok
    assert "ngram" in r["한국어 검색"].detail and "이 DB에서는 한국어 검색을 쓸 수 없습니다" in r["한국어 검색"].detail


def test_old_server_version_fails(own_engine, monkeypatch):
    monkeypatch.setattr(check, "MIN_VERSION", (99, 0))
    [r] = check.check_database(own_engine)
    assert not r.ok and "99.0" in r.detail


def test_unencrypted_connection_fails_check(engine):
    from sqlalchemy import create_engine
    e = create_engine(engine.url, connect_args={"ssl_disabled": True})
    r = _by_name(check.check_database(e))
    assert not r["암호화"].ok and "MEETING_DB_REQUIRE_TLS" in r["암호화"].detail
    e.dispose()


def test_connection_failure_stops_and_hides_password():
    [r] = check.check_database(make_engine("mysql+pymysql://root:s3cret-pw@127.0.0.1:1/x"))
    assert r.name == "접속" and not r.ok and "s3cret-pw" not in r.detail


@pytest.mark.parametrize("ok, code", [(True, 0), (False, 1)])
def test_cli_exit_code(monkeypatch, capsys, ok, code):
    from types import SimpleNamespace
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(database_url="mysql+pymysql://u:p@h/x"))
    monkeypatch.setattr(check, "check_database", lambda e: [check.CheckResult("접속", ok, "8.4.0")])
    assert cli.main(["db-check"]) == code
    assert ("[확인] 접속: 8.4.0" if ok else "[실패] 접속: 8.4.0") in capsys.readouterr().out
