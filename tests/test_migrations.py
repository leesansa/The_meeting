"""마이그레이션을 운영 중인 DB에 적용할 때의 동작 (별도 테스트 DB 사용)."""
import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.conftest import ROOT, TEST_URL, temporary_database

MIG_URL = os.environ.get("MEETING_MIGRATION_TEST_DATABASE_URL") or TEST_URL


@pytest.mark.parametrize("name", ["meeting", "mysql", "meeting_mig", "bad`_test", "x_test?db=meeting"])
def test_unsafe_database_is_rejected_before_connecting(name):
    with pytest.raises(ValueError, match="테스트 DB"):
        with temporary_database(f"mysql+pymysql://localhost/{name}"):
            pytest.fail("테스트 DB 검증 실패")


@pytest.fixture
def migration_db():
    with temporary_database(MIG_URL) as db:
        yield db


def test_migration_0004_backfills_from_access_log(migration_db):
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", migration_db.render_as_string(hide_password=False).replace("%", "%%"))
    command.upgrade(cfg, "0003")
    e = create_engine(migration_db)
    with e.begin() as c:
        c.execute(text("INSERT INTO people (id, email, name, role) VALUES (1, 'boss@x.com', '관리자', 'admin')"))
        c.execute(text("INSERT INTO identities (id, platform, external_id, person_id) VALUES "
                       "(10, 'discord', '7', 1), (11, 'slack', 'U1', 1), (12, 'slack', 'U2', NULL)"))
        c.execute(text("INSERT INTO access_log (person_id, action, params, created_at) VALUES "
                       "(1, 'link_identity', JSON_OBJECT('identity_id', 10, 'from', NULL, 'to', 1), NOW()),"
                       "(1, 'link_identity', JSON_OBJECT('identity_id', 12, 'from', 1, 'to', NULL), NOW()),"
                       "(1, 'search', JSON_OBJECT('identity_id', 11), NOW())"))
    command.upgrade(cfg, "head")
    with e.connect() as c:
        rows = dict(c.execute(text("SELECT id, linked_manually FROM identities ORDER BY id")).all())
    e.dispose()
    assert rows == {10: 1, 11: 0, 12: 1}


def test_migration_db_never_equals_the_main_test_db(engine, migration_db):
    assert migration_db.database != engine.url.database
    assert migration_db.database != make_url(MIG_URL).database
    assert engine.url.database != make_url(TEST_URL).database
