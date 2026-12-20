"""마이그레이션을 운영 중인 DB에 적용할 때의 동작 (별도 테스트 DB 사용)."""
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from tests.conftest import ROOT, TEST_URL, _recreate_database

MIG_URL = os.environ.get("MEETING_MIGRATION_TEST_DATABASE_URL", TEST_URL.replace("/meeting_test", "/meeting_mig_test"))


def _cfg():
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", MIG_URL.replace("%", "%%"))
    return cfg


def test_migration_0004_backfills_from_access_log():
    _recreate_database(MIG_URL)
    command.upgrade(_cfg(), "0003")
    e = create_engine(MIG_URL)
    with e.begin() as c:
        c.execute(text("INSERT INTO people (id, email, name, role) VALUES (1, 'boss@x.com', '관리자', 'admin')"))
        c.execute(text("INSERT INTO identities (id, platform, external_id, person_id) VALUES "
                       "(10, 'discord', '7', 1), (11, 'slack', 'U1', 1), (12, 'slack', 'U2', NULL)"))
        c.execute(text("INSERT INTO access_log (person_id, action, params, created_at) VALUES "
                       "(1, 'link_identity', JSON_OBJECT('identity_id', 10, 'from', NULL, 'to', 1), NOW()),"
                       "(1, 'link_identity', JSON_OBJECT('identity_id', 12, 'from', 1, 'to', NULL), NOW()),"
                       "(1, 'search', JSON_OBJECT('identity_id', 11), NOW())"))
    command.upgrade(_cfg(), "head")
    with e.connect() as c:
        rows = dict(c.execute(text("SELECT id, linked_manually FROM identities ORDER BY id")).all())
    e.dispose()
    assert rows == {10: 1, 11: 0, 12: 1}
