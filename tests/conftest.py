import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from meeting.db.engine import make_engine, session_factory
from meeting.db.tables import metadata

TEST_URL = os.environ.get(
    "MEETING_TEST_DATABASE_URL",
    "mysql+pymysql://root:root@127.0.0.1:3306/meeting_test?charset=utf8mb4",
)
ROOT = Path(__file__).resolve().parents[1]


def _recreate_database(url: str) -> None:
    u = make_url(url)
    server = create_engine(u.set(database="mysql"))
    with server.begin() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS `{u.database}`"))
        c.execute(text(
            f"CREATE DATABASE `{u.database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
        ))
    server.dispose()


@pytest.fixture(scope="session")
def engine():
    _recreate_database(TEST_URL)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", TEST_URL.replace("%", "%%"))
    command.upgrade(cfg, "head")
    e = make_engine(TEST_URL)
    yield e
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
def session(sessions):
    with sessions() as s:
        yield s
        s.rollback()
