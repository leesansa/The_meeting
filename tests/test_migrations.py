"""마이그레이션을 운영 중인 DB에 적용할 때의 동작 (별도 테스트 DB 사용)."""
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.conftest import ROOT, TEST_URL, _recreate_database

def migration_url(test_url: str) -> str:
    """기본 테스트 DB와 절대 같지 않은 이름(<테스트 DB>_mig). 같으면 세션 전체의 테이블이 지워진다."""
    u = make_url(test_url)
    return u.set(database=f"{u.database}_mig").render_as_string(hide_password=False)


MIG_URL = os.environ.get("MEETING_MIGRATION_TEST_DATABASE_URL") or migration_url(TEST_URL)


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


def test_migration_db_never_equals_the_main_test_db():
    from tests import test_migrations as tm
    for url in ("mysql+pymysql://u:p@h:3306/meeting_ci?charset=utf8mb4",
                "mysql+pymysql://u:p@h:3306/meeting_test?charset=utf8mb4"):
        mig = tm.migration_url(url)
        assert make_url(mig).database != make_url(url).database
        assert make_url(mig).database.endswith("_mig")
