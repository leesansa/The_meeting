import os
import re
from contextlib import contextmanager
from pathlib import Path
from secrets import token_hex

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from meeting.auth import resolve_role
from meeting.db.engine import make_engine, session_factory
from meeting.db.tables import metadata

TEST_URL = os.environ.get(
    "MEETING_TEST_DATABASE_URL",
    "mysql+pymysql://root:root@127.0.0.1:3306/meeting_test?charset=utf8mb4",
)
ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def temporary_database(url: str):
    u = make_url(url)
    if not re.fullmatch(r"[a-zA-Z0-9_]+_(test|ci)(_mig)?", u.database or ""):
        raise ValueError("테스트 DB 이름은 _test 또는 _ci로 끝나야 합니다 (마이그레이션은 _mig 추가 가능)")
    if {"db", "database", "init_command"} & u.query.keys():
        raise ValueError("테스트 DB를 변경하는 접속 옵션은 사용할 수 없습니다")
    # 기존 DB는 건드리지 않는다. CREATE가 성공한 경우에만 해당 DB를 정리한다.
    name = f"{u.database}_{token_hex(6)}"
    server = create_engine(u.set(database="mysql"))
    try:
        with server.begin() as c:
            c.execute(text(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"))
        try:
            yield u.set(database=name)
        finally:
            with server.begin() as c:
                c.execute(text(f"DROP DATABASE `{name}`"))
    finally:
        server.dispose()


@pytest.fixture(scope="session")
def engine():
    with temporary_database(TEST_URL) as db:
        url = db.render_as_string(hide_password=False)
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.upgrade(cfg, "head")
        e = make_engine(url)
        try:
            yield e
        finally:
            e.dispose()


@pytest.fixture
def sessions(engine):
    with engine.begin() as c:
        c.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for t in reversed(metadata.sorted_tables):
            c.execute(text(f"TRUNCATE TABLE `{t.name}`"))
        c.execute(text("SET FOREIGN_KEY_CHECKS=1"))
    return session_factory(engine)


@pytest.fixture
def boss_admin(session):
    return resolve_role(session, "boss@x.com", frozenset({"boss@x.com"}))


@pytest.fixture
def session(sessions):
    with sessions() as s:
        yield s
        s.rollback()
